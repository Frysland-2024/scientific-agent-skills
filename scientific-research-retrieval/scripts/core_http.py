"""Polite HTTP client, SQLite TTL cache, per-host rate limiter, retry/backoff, and resumable downloader.

Strictly enforces scientific compliance:
- Never bypasses paywalls, HTTP 401/403 access controls, or anti-bot/CAPTCHA challenges.
- Uses polite User-Agent with contact email and per-domain rate limiting.
- Caches API responses in SQLite for deterministic replay and minimal remote load.
- Supports HTTP Range resume and magic-byte content validation on file downloads.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import re
import sqlite3
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple

SKILL_VERSION = "1.0.0"
DEFAULT_CONTACT_EMAIL = ""
_SECRET_QUERY_PARAMS = frozenset({"api_key", "apikey", "key", "token", "access_token", "auth_token"})

# Per-domain minimum request spacing (seconds) to respect public API norms
HOST_MIN_INTERVALS: Dict[str, float] = {
    "export.arxiv.org": 3.1,
    "arxiv.org": 2.0,
    "api.semanticscholar.org": 1.6,
    "www.crystallography.net": 0.5,
    "qiserver.ugr.es": 0.35,
    "cod.ibt.lt": 0.5,
    "api.crossref.org": 0.25,
    "api.openalex.org": 0.25,
    "api.unpaywall.org": 0.25,
    "zenodo.org": 0.4,
    "api.datacite.org": 0.4,
    "api.figshare.com": 0.35,
    "datadryad.org": 0.4,
    "archive.materialscloud.org": 0.4,
}

CHALLENGE_SIGNATURES = (
    b"cf-chl-bypass",
    b"cf-turnstile",
    b"verify you are human",
    b"just a moment...",
    b"enable javascript and cookies to continue",
    b"g-recaptcha",
    b"hcaptcha.com/1/api.js",
)


def get_contact_email() -> str:
    email = (os.getenv("DISCOVERY_EMAIL") or "").strip()
    return email if "@" in email else DEFAULT_CONTACT_EMAIL


def redact_url_secrets(url: str) -> str:
    """Strip sensitive query parameter values (e.g., api_key, token) before caching or logging."""
    try:
        parsed = urllib.parse.urlsplit(url)
        if not parsed.query:
            return url
        pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        cleaned = [
            (k, "REDACTED" if k.lower() in _SECRET_QUERY_PARAMS else v)
            for k, v in pairs
        ]
        if cleaned == pairs:
            return url
        new_query = urllib.parse.urlencode(cleaned, doseq=True)
        return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_query, parsed.fragment))
    except Exception:
        return url.split("?")[0]


def build_user_agent() -> str:
    email = get_contact_email()
    if email:
        return f"ScientificDiscovery/{SKILL_VERSION} (mailto:{email})"
    return f"ScientificDiscovery/{SKILL_VERSION}"


def make_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if hasattr(ssl, "OP_LEGACY_SERVER_CONNECT"):
        ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
    return ctx


class HostRateLimiter:
    """Thread-safe per-host minimum-interval rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next_allowed: Dict[str, float] = {}

    def wait(self, url: str) -> None:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        interval = HOST_MIN_INTERVALS.get(host, 0.2)
        sleep_for = 0.0
        with self._lock:
            now = time.monotonic()
            allowed = self._next_allowed.get(host, 0.0)
            if now < allowed:
                sleep_for = allowed - now
                self._next_allowed[host] = allowed + interval
            else:
                self._next_allowed[host] = now + interval
        if sleep_for > 0:
            time.sleep(sleep_for)

    def penalize(self, url: str, delay_seconds: float) -> None:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        with self._lock:
            now = time.monotonic()
            self._next_allowed[host] = max(self._next_allowed.get(host, 0.0), now + delay_seconds)


GLOBAL_RATE_LIMITER = HostRateLimiter()


class DiskCache:
    """Thread-safe SQLite disk cache for API metadata responses."""

    def __init__(self, cache_dir: pathlib.Path, default_ttl: int = 86400 * 7) -> None:
        self.cache_dir = pathlib.Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.cache_dir / "http_cache.sqlite"
        self.default_ttl = int(default_ttl)
        self._lock = threading.Lock()
        self._init_db()

    def _init_db(self) -> None:
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=30)
            try:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS http_cache (
                        cache_key TEXT PRIMARY KEY,
                        method TEXT NOT NULL,
                        url TEXT NOT NULL,
                        status_code INTEGER NOT NULL,
                        content_type TEXT,
                        body BLOB NOT NULL,
                        created_ts REAL NOT NULL,
                        ttl_seconds INTEGER NOT NULL,
                        hit_count INTEGER NOT NULL DEFAULT 0
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def make_key(method: str, url: str, post_body: Optional[bytes] = None) -> str:
        h = hashlib.sha256()
        h.update(method.upper().encode("utf-8"))
        h.update(b"\x00")
        h.update(url.encode("utf-8"))
        h.update(b"\x00")
        if post_body:
            h.update(post_body)
        return h.hexdigest()

    def get(self, key: str) -> Optional[Tuple[int, str, bytes]]:
        now = time.time()
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=30)
            try:
                row = conn.execute(
                    "SELECT status_code, content_type, body, created_ts, ttl_seconds FROM http_cache WHERE cache_key = ?",
                    (key,),
                ).fetchone()
                if not row:
                    return None
                status_code, content_type, body, created_ts, ttl_seconds = row
                if ttl_seconds > 0 and (now - created_ts) > ttl_seconds:
                    return None
                conn.execute(
                    "UPDATE http_cache SET hit_count = hit_count + 1 WHERE cache_key = ?",
                    (key,),
                )
                conn.commit()
                return int(status_code), str(content_type or ""), bytes(body)
            finally:
                conn.close()

    def put(self, key: str, method: str, url: str, status_code: int, content_type: str, body: bytes, ttl: Optional[int] = None) -> None:
        eff_ttl = self.default_ttl if ttl is None else int(ttl)
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=30)
            try:
                conn.execute(
                    """
                    INSERT INTO http_cache (cache_key, method, url, status_code, content_type, body, created_ts, ttl_seconds, hit_count)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                    ON CONFLICT(cache_key) DO UPDATE SET
                        status_code=excluded.status_code,
                        content_type=excluded.content_type,
                        body=excluded.body,
                        created_ts=excluded.created_ts,
                        ttl_seconds=excluded.ttl_seconds
                    """,
                    (key, method.upper(), url, int(status_code), content_type, sqlite3.Binary(body), time.time(), eff_ttl),
                )
                conn.commit()
            finally:
                conn.close()

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=30)
            try:
                row = conn.execute("SELECT COUNT(*), COALESCE(SUM(hit_count), 0), COALESCE(SUM(LENGTH(body)), 0) FROM http_cache").fetchone()
                return {
                    "db_path": str(self.db_path),
                    "entries": int(row[0] or 0),
                    "total_hits": int(row[1] or 0),
                    "total_bytes": int(row[2] or 0),
                }
            finally:
                conn.close()


def _detect_challenge_or_paywall(status_code: int, content_type: str, sample_bytes: bytes) -> Optional[str]:
    low = sample_bytes[:4096].lower()
    for sig in CHALLENGE_SIGNATURES:
        if sig in low:
            return "anti_bot_or_captcha_challenge"
    if status_code in (401, 402, 403, 451):
        return f"http_{status_code}_access_restricted"
    return None


class AccessRestrictedError(RuntimeError):
    """Raised when a target resource is gated by access control, paywall, or anti-bot challenge."""

    def __init__(self, url: str, reason: str, http_status: Optional[int] = None) -> None:
        super().__init__(f"Access restricted ({reason}) for {url}")
        self.url = url
        self.reason = reason
        self.http_status = http_status


def build_url(url: str, params: Optional[Dict[str, Any]] = None) -> str:
    if not params:
        return url
    clean = {k: v for k, v in params.items() if v is not None and v != ""}
    if not clean:
        return url
    sep = "&" if "?" in url else "?"
    return url + sep + urllib.parse.urlencode(clean, doseq=True)


def http_request_bytes(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    post_json: Optional[Dict[str, Any]] = None,
    extra_headers: Optional[Dict[str, str]] = None,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
    timeout: float = 22.0,
    max_retries: int = 3,
) -> Tuple[bytes, Dict[str, Any]]:
    """Perform a polite, cached, retry-resilient HTTP request returning (body_bytes, meta)."""
    full_url = build_url(url, params)
    safe_url = redact_url_secrets(full_url)
    method = "POST" if post_json is not None else "GET"
    body_bytes = json.dumps(post_json, sort_keys=True).encode("utf-8") if post_json is not None else None
    cache_key = DiskCache.make_key(method, safe_url, body_bytes)

    if cache is not None and use_cache:
        cached = cache.get(cache_key)
        if cached is not None:
            status_code, content_type, data = cached
            if status_code == 404:
                raise urllib.error.HTTPError(safe_url, 404, "Cached Not Found", hdrs=None, fp=None)
            return data, {
                "url": safe_url,
                "status_code": status_code,
                "content_type": content_type,
                "cache_hit": True,
                "attempts": 0,
            }

    headers = {
        "User-Agent": build_user_agent(),
        "Accept": "application/json, text/plain, application/xml, */*",
        "Connection": "close",
    }
    if post_json is not None:
        headers["Content-Type"] = "application/json"
    if extra_headers:
        headers.update(extra_headers)

    ssl_ctx = make_ssl_context() if full_url.lower().startswith("https://") else None
    last_err: Optional[Exception] = None

    for attempt in range(1, max_retries + 1):
        GLOBAL_RATE_LIMITER.wait(full_url)
        req = urllib.request.Request(full_url, data=body_bytes, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx) as resp:
                status_code = int(getattr(resp, "status", 200))
                content_type = resp.headers.get("Content-Type", "")
                raw = resp.read()
                gate = _detect_challenge_or_paywall(status_code, content_type, raw)
                if gate:
                    raise AccessRestrictedError(safe_url, gate, status_code)
                if cache is not None and 200 <= status_code < 300:
                    cache.put(cache_key, method, safe_url, status_code, content_type, raw)
                return raw, {
                    "url": safe_url,
                    "status_code": status_code,
                    "content_type": content_type,
                    "cache_hit": False,
                    "attempts": attempt,
                }
        except AccessRestrictedError:
            raise
        except urllib.error.HTTPError as e:
            code = int(e.code)
            err_sample = b""
            try:
                err_sample = e.read(4096)
            except Exception:
                pass
            gate = _detect_challenge_or_paywall(code, e.headers.get("Content-Type", "") if e.headers else "", err_sample)
            if gate:
                raise AccessRestrictedError(safe_url, gate, code) from e
            if code == 404:
                if cache is not None:
                    cache.put(cache_key, method, safe_url, 404, "text/plain", b"", ttl=3600)
                raise
            if code in (429, 500, 502, 503, 504) and attempt < max_retries:
                retry_after = 0.0
                if e.headers and e.headers.get("Retry-After"):
                    try:
                        retry_after = float(e.headers["Retry-After"])
                    except ValueError:
                        retry_after = 0.0
                backoff = min(20.0, max(retry_after, 1.5 * (2 ** (attempt - 1))))
                GLOBAL_RATE_LIMITER.penalize(full_url, backoff)
                time.sleep(backoff)
                last_err = e
                continue
            raise
        except (urllib.error.URLError, ssl.SSLError, TimeoutError, ConnectionError) as e:
            last_err = e
            if attempt < max_retries:
                backoff = min(10.0, 1.2 * (2 ** (attempt - 1)))
                time.sleep(backoff)
                continue
            raise

    assert last_err is not None
    raise last_err


def http_request_json(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    post_json: Optional[Dict[str, Any]] = None,
    extra_headers: Optional[Dict[str, str]] = None,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
    timeout: float = 22.0,
    max_retries: int = 3,
) -> Tuple[Any, Dict[str, Any]]:
    raw, meta = http_request_bytes(
        url=url,
        params=params,
        post_json=post_json,
        extra_headers=extra_headers,
        cache=cache,
        use_cache=use_cache,
        timeout=timeout,
        max_retries=max_retries,
    )
    return json.loads(raw.decode("utf-8", errors="replace")), meta


def download_file_resumable(
    url: str,
    dest_path: pathlib.Path,
    max_bytes: int = 250 * 1024 * 1024,
    timeout: float = 45.0,
    max_retries: int = 3,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Download a file legally with HTTP Range resume, SHA-256 calculation, and HTML/paywall trap protection."""
    dest = pathlib.Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    if dest.exists() and dest.stat().st_size > 0:
        h = hashlib.sha256()
        with dest.open("rb") as f:
            while chunk := f.read(1024 * 1024):
                h.update(chunk)
        return {
            "status": "cached_existing_file",
            "url": url,
            "final_url": url,
            "path": str(dest),
            "bytes": dest.stat().st_size,
            "sha256": h.hexdigest(),
            "resumed": False,
        }

    part_path = dest.with_name(dest.name + ".part")
    ssl_ctx = make_ssl_context() if url.lower().startswith("https://") else None
    last_err: Optional[Exception] = None

    for attempt in range(1, max_retries + 1):
        existing_len = part_path.stat().st_size if part_path.exists() else 0
        headers = {
            "User-Agent": build_user_agent(),
            "Accept": "*/*",
            "Connection": "close",
        }
        if existing_len > 0:
            headers["Range"] = f"bytes={existing_len}-"
        if extra_headers:
            headers.update(extra_headers)

        GLOBAL_RATE_LIMITER.wait(url)
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx) as resp:
                code = int(getattr(resp, "status", 200))
                final_url = resp.geturl()
                ctype = (resp.headers.get("Content-Type") or "").lower()
                clen_hdr = resp.headers.get("Content-Length")
                if clen_hdr and clen_hdr.isdigit():
                    projected = int(clen_hdr) + (existing_len if code == 206 else 0)
                    if projected > max_bytes:
                        return {
                            "status": "skipped_size_limit",
                            "url": url,
                            "final_url": final_url,
                            "projected_bytes": projected,
                            "max_bytes": max_bytes,
                        }

                resumed = (code == 206 and existing_len > 0)
                mode = "ab" if resumed else "wb"
                total = existing_len if resumed else 0
                first_chunk = b""

                with part_path.open(mode) as out_f:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        if not first_chunk and total == 0:
                            first_chunk = chunk[:4096]
                            gate = _detect_challenge_or_paywall(code, ctype, first_chunk)
                            if gate:
                                raise AccessRestrictedError(url, gate, code)
                        total += len(chunk)
                        if total > max_bytes:
                            raise RuntimeError(f"Download exceeded max_bytes ({max_bytes})")
                        out_f.write(chunk)

                # Inspect first 4KB of assembled file to prevent HTML landing page masquerading as data
                with part_path.open("rb") as chk_f:
                    head_sample = chk_f.read(4096)
                expected_ext = dest.suffix.lower()
                head_strip = head_sample.lstrip().lower()
                is_html = head_strip.startswith((b"<!doctype html", b"<html")) or (b"<head>" in head_strip and b"<body" in head_strip)
                if is_html and expected_ext not in (".html", ".htm"):
                    part_path.unlink(missing_ok=True)
                    return {
                        "status": "rejected_html_landing_or_paywall",
                        "url": url,
                        "final_url": final_url,
                        "content_type": ctype,
                        "note": f"Target {expected_ext} returned an HTML landing/login page rather than raw scientific data.",
                    }

                h = hashlib.sha256()
                with part_path.open("rb") as rf:
                    while blk := rf.read(1024 * 1024):
                        h.update(blk)
                sha256 = h.hexdigest()
                part_path.replace(dest)
                return {
                    "status": "downloaded",
                    "url": url,
                    "final_url": final_url,
                    "content_type": ctype,
                    "path": str(dest),
                    "bytes": dest.stat().st_size,
                    "sha256": sha256,
                    "resumed": resumed,
                    "attempts": attempt,
                }
        except AccessRestrictedError as e:
            return {
                "status": "restricted",
                "url": url,
                "reason": e.reason,
                "http_status": e.http_status,
            }
        except urllib.error.HTTPError as e:
            code = int(e.code)
            if code == 416 and part_path.exists():
                # Range not satisfiable: reset partial file and retry clean once
                part_path.unlink(missing_ok=True)
                continue
            if code in (401, 402, 403, 404, 410, 451):
                return {
                    "status": "restricted" if code in (401, 402, 403, 451) else "not_found",
                    "url": url,
                    "http_status": code,
                    "reason": f"HTTP {code}",
                }
            last_err = e
            if attempt < max_retries:
                time.sleep(min(15.0, 1.5 * (2 ** (attempt - 1))))
                continue
        except Exception as e:
            last_err = e
            if attempt < max_retries:
                time.sleep(min(10.0, 1.2 * (2 ** (attempt - 1))))
                continue

    return {
        "status": "error",
        "url": url,
        "error": f"{type(last_err).__name__}: {last_err}" if last_err else "Unknown download failure",
        "partial_preserved": part_path.exists(),
    }
