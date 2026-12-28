#!/usr/bin/env python3
"""Scientific Discovery Skill v1.0.0 — Unified CLI & Python API.

Supports both:
1. Subcommand mode (recommended for rich workflows):
   - discover.py preflight [--cache-dir ...] [--workspace-root ...]
   - discover.py search "<query>" [--sources ...] [--elements ...] [--formula ...] [--sg ...] [--limit ...] [--out ...]
   - discover.py trace "<doi>" [--depth 1|2] [--out ...]
   - discover.py fetch "<url>" --dest <file_or_dir> [--expected-sha256 ...] [--verify-cif] [--workspace-root ...]
   - discover.py inspect <path> [--verify-cif] [--workspace-root ...]
   - discover.py register --json <record.json> --registry <registry.jsonl> [--csv <registry.csv>]

2. Legacy v0.3 positional mode (100% backwards-compatible):
   - discover.py "KNN XRD" --out search.json
   - discover.py "10.1016/j.xcrp.2025.102602" --trace --out trace.json
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import time
import urllib.parse
from typing import Any, Callable, Dict, List, Optional

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from adapters import (
    ALL_SEARCH_SOURCES,
    COD_MIRRORS,
    dispatch_search,
    is_valid_doi,
    normalize_doi,
)
from asset_audit import (
    WorkspaceIndex,
    compute_sha256,
    detect_file_type,
    upsert_registry_record,
    verify_cif_physics,
)
from core_http import (
    SKILL_VERSION,
    DiskCache,
    download_file_resumable,
    get_contact_email,
    http_request_json,
)
from trace_engine import run_parallel, safe_call, trace_recursive, trace_single_doi

DEFAULT_LITERATURE_AND_DATA_SOURCES = "crossref,openalex,europepmc,zenodo,datacite,figshare,dryad,materials_cloud,mendeley_data"
SUBCOMMANDS = {"preflight", "search", "trace", "fetch", "inspect", "register"}


# ---- Backwards-compatible v0.3 Python API functions ----

def doi(s: Any) -> str:
    return normalize_doi(s)


def safe(fn: Callable[[], Any]) -> Dict[str, Any]:
    return safe_call(fn)


def parallel(jobs: Dict[str, Callable[[], Any]]) -> Dict[str, Dict[str, Any]]:
    return run_parallel(jobs, max_workers=5)


def get(url: str, params: Optional[Dict[str, Any]] = None, post: Optional[Dict[str, Any]] = None) -> Any:
    data, _ = http_request_json(url, params=params, post_json=post, use_cache=False)
    return data


def search(
    s: str,
    q: str,
    n: int = 10,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
    **kwargs: Any,
) -> List[Dict[str, Any]]:
    return dispatch_search(s, q, limit=n, cache=cache, use_cache=use_cache, **kwargs)


def trace(
    d: str,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
    depth: int = 1,
) -> Dict[str, Any]:
    """Trace DOI-linked papers, datasets, supplements, and CIFs.

    Note: Preserves compatibility with v0.3 unit tests that patch `discover.parallel`.
    """
    nd = doi(d)
    if not is_valid_doi(nd):
        raise ValueError(f"Invalid DOI: {d!r}")

    # Compatibility path if a unit test patches `discover.parallel`
    if parallel is not _ORIG_PARALLEL:
        q = urllib.parse.quote(nd, safe="/")
        jobs = {
            "crossref": lambda: get("https://api.crossref.org/works/" + q)["message"],
            "datacite_record": lambda: get("https://api.datacite.org/dois/" + q)["data"],
            "datacite_related": lambda: search("datacite", f'relatedIdentifiers.relatedIdentifier:"{nd}"', 30),
            "zenodo_related": lambda: search("zenodo", f'related.identifiers.identifier:"{nd}"', 30),
            "europepmc": lambda: search("europepmc", f'DOI:"{nd}"', 10),
            "unpaywall": lambda: search("unpaywall", nd, 1),
        }
        sources = parallel(jobs)
        candidates = []

        def add(url: Any, source: str, kind: str, license_meta: Any = None) -> None:
            if isinstance(url, str) and url.startswith("https://"):
                candidates.append(
                    {"url": url, "source": source, "kind": kind, "license_metadata": license_meta, "review_required": True}
                )

        cr = sources.get("crossref", {}).get("data", {}) or {}
        for x in cr.get("link", []):
            add(x.get("URL"), "crossref", "fulltext_candidate", cr.get("license"))
        for typ, rows in cr.get("relation", {}).items():
            for x in rows:
                if x.get("id-type") == "doi":
                    add("https://doi.org/" + x["id"], "crossref", typ)
        for x in sources.get("unpaywall", {}).get("data", []):
            for loc in x.get("oa_locations", []):
                add(loc.get("url_for_pdf") or loc.get("url"), "unpaywall", "oa_candidate", loc.get("license"))
        for x in sources.get("datacite_related", {}).get("data", []):
            a = x.get("attributes", {})
            add(a.get("url"), "datacite", "related_dataset_candidate", a.get("rightsList"))
        for x in sources.get("zenodo_related", {}).get("data", []):
            for f in x.get("files", []):
                add(
                    f.get("download_url") or f.get("links", {}).get("content") or f.get("links", {}).get("self"),
                    "zenodo",
                    "file_candidate",
                    x.get("metadata", {}).get("license"),
                )
        for x in sources.get("europepmc", {}).get("data", []):
            for loc in x.get("fullTextUrlList", {}).get("fullTextUrl", []):
                add(loc.get("url"), "europepmc", "fulltext_candidate")
        return {
            "doi": nd,
            "sources": sources,
            "candidates": candidates,
            "note": "Candidates are not verified sample-level evidence; related search may be incomplete.",
        }

    return trace_recursive(nd, depth=depth, cache=cache, use_cache=use_cache)


_ORIG_PARALLEL = parallel


# ---- Helpers ----

def _resolve_default_cache_dir(explicit: Optional[str] = None) -> pathlib.Path:
    if explicit:
        return pathlib.Path(explicit)
    env_dir = os.getenv("SCIENTIFIC_DISCOVERY_CACHE_DIR")
    if env_dir:
        return pathlib.Path(env_dir)
    if os.name == "nt":
        local_app_data = os.getenv("LOCALAPPDATA")
        if local_app_data:
            return pathlib.Path(local_app_data) / "scientific-discovery" / "cache"
    xdg_cache = os.getenv("XDG_CACHE_HOME")
    if xdg_cache:
        return pathlib.Path(xdg_cache) / "scientific-discovery"
    return pathlib.Path.home() / ".cache" / "scientific-discovery"


def _resolve_workspace_root(explicit: Optional[str] = None) -> Optional[pathlib.Path]:
    if explicit:
        p = pathlib.Path(explicit)
        return p if p.exists() else None
    env_ws = os.getenv("SCIENTIFIC_DISCOVERY_WORKSPACE_ROOT")
    if env_ws:
        p = pathlib.Path(env_ws)
        return p if p.exists() else None
    return None


def _resolve_index_config(explicit: Optional[str] = None) -> Optional[pathlib.Path]:
    if explicit:
        p = pathlib.Path(explicit)
        return p if p.exists() else None
    env_cfg = os.getenv("SCIENTIFIC_DISCOVERY_INDEX_CONFIG")
    if env_cfg:
        p = pathlib.Path(env_cfg)
        return p if p.exists() else None
    return None


def _write_output(payload_obj: Dict[str, Any], out_path: Optional[str], overwrite: bool = False) -> None:
    payload_obj.setdefault("skill_version", SKILL_VERSION)
    payload_obj.setdefault("retrieved_utc", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    txt = json.dumps(payload_obj, ensure_ascii=False, indent=2)
    if out_path:
        p = pathlib.Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        mode = "w" if overwrite else "x"
        with p.open(mode, encoding="utf-8") as f:
            f.write(txt + "\n")
    else:
        sys.stdout.buffer.write((txt + "\n").encode("utf-8", errors="replace"))


# ---- Subcommand handlers ----

def cmd_preflight(args: argparse.Namespace) -> int:
    cache = DiskCache(_resolve_default_cache_dir(args.cache_dir))
    ws_root = _resolve_workspace_root(args.workspace_root)
    idx_cfg = _resolve_index_config(args.index_config)
    ws_idx = WorkspaceIndex(ws_root, args.registry, index_config=idx_cfg)
    has_pymatgen = False
    pymatgen_ver = None
    try:
        import pymatgen
        has_pymatgen = True
        pymatgen_ver = getattr(pymatgen, "__version__", "installed")
    except Exception:
        pass

    report: Dict[str, Any] = {
        "command": "preflight",
        "python_executable": sys.executable,
        "python_version": sys.version.split()[0],
        "contact_email_configured": bool(get_contact_email()),
        "env_keys_configured": {
            "DISCOVERY_EMAIL": bool(os.getenv("DISCOVERY_EMAIL")),
            "OPENALEX_API_KEY": bool(os.getenv("OPENALEX_API_KEY")),
            "S2_API_KEY": bool(os.getenv("S2_API_KEY") or os.getenv("SEMANTIC_SCHOLAR_API_KEY")),
            "MP_API_KEY": bool(os.getenv("MP_API_KEY")),
            "SCIENTIFIC_DISCOVERY_CACHE_DIR": bool(os.getenv("SCIENTIFIC_DISCOVERY_CACHE_DIR")),
            "SCIENTIFIC_DISCOVERY_WORKSPACE_ROOT": bool(os.getenv("SCIENTIFIC_DISCOVERY_WORKSPACE_ROOT")),
            "SCIENTIFIC_DISCOVERY_INDEX_CONFIG": bool(os.getenv("SCIENTIFIC_DISCOVERY_INDEX_CONFIG")),
        },
        "pymatgen": {"available": has_pymatgen, "version": pymatgen_ver},
        "cache": cache.stats(),
        "workspace_dedup_index": {
            "workspace_root": str(ws_root) if ws_root else None,
            "index_config": str(idx_cfg) if idx_cfg else None,
            "indexed_sha256_count": len(ws_idx.sha_map),
            "indexed_cod_id_count": len(ws_idx.cod_map),
            "indexed_benchmark_dois": len(ws_idx.doi_map),
        },
        "registered_adapters": list(ALL_SEARCH_SOURCES),
        "cod_mirrors": COD_MIRRORS,
    }
    _write_output(report, args.out, overwrite=args.overwrite)
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    cache = DiskCache(_resolve_default_cache_dir(args.cache_dir))
    use_cache = not args.no_cache
    n = max(1, min(100, args.limit))
    srcs = [s.strip().lower() for s in args.sources.split(",") if s.strip()]

    jobs: Dict[str, Callable[[], Any]] = {}
    for s in srcs:
        jobs[s] = lambda s=s: dispatch_search(
            source=s,
            query=args.query,
            limit=n,
            title=args.title,
            author=args.author,
            doi=args.doi,
            elements=args.elements,
            exclude_elements=args.exclude_elements,
            strict_element_count=args.strict_elements,
            formula=args.formula,
            space_group_number=args.sg,
            cache=cache,
            use_cache=use_cache,
        )

    raw_results = run_parallel(jobs, max_workers=min(6, max(1, len(jobs))))

    # Cross-source DOI deduplication summary
    unique_records: List[Dict[str, Any]] = []
    doi_seen: Dict[str, Dict[str, Any]] = {}
    for src_name, res in raw_results.items():
        if res.get("status") != "ok":
            continue
        for item in (res.get("data") or []):
            d = normalize_doi(item.get("doi")) if isinstance(item, dict) else ""
            if d and d in doi_seen:
                merged_srcs = doi_seen[d].setdefault("matched_sources", [doi_seen[d].get("source")])
                if src_name not in merged_srcs:
                    merged_srcs.append(src_name)
                for lnk in (item.get("candidate_links") or []):
                    if lnk not in doi_seen[d].setdefault("candidate_links", []):
                        doi_seen[d]["candidate_links"].append(lnk)
                if not doi_seen[d].get("abstract") and item.get("abstract"):
                    doi_seen[d]["abstract"] = item["abstract"]
                if not doi_seen[d].get("files") and item.get("files"):
                    doi_seen[d]["files"] = item["files"]
            else:
                rec_copy = dict(item)
                rec_copy["matched_sources"] = [src_name]
                if d:
                    doi_seen[d] = rec_copy
                unique_records.append(rec_copy)

    payload = {
        "command": "search",
        "query": args.query,
        "filters": {
            "title": args.title,
            "author": args.author,
            "doi": args.doi,
            "elements": args.elements,
            "exclude_elements": args.exclude_elements,
            "strict_elements": args.strict_elements,
            "formula": args.formula,
            "space_group_number": args.sg,
        },
        "sources": raw_results,
        "deduplicated_count": len(unique_records),
        "deduplicated_records": unique_records,
        "cache_stats": cache.stats(),
    }
    _write_output(payload, args.out, overwrite=args.overwrite)
    return 0 if any(v.get("status") == "ok" for v in raw_results.values()) else 1


def cmd_trace(args: argparse.Namespace) -> int:
    cache = DiskCache(_resolve_default_cache_dir(args.cache_dir))
    use_cache = not args.no_cache
    ws_idx = WorkspaceIndex(
        _resolve_workspace_root(args.workspace_root),
        args.registry,
        index_config=_resolve_index_config(args.index_config),
    )
    res = trace_recursive(
        args.doi,
        depth=max(1, min(3, args.depth)),
        max_related_dois=args.max_related,
        cache=cache,
        use_cache=use_cache,
    )
    res["command"] = "trace"
    res["workspace_check"] = ws_idx.check(doi=res["doi"])
    res["cache_stats"] = cache.stats()
    _write_output(res, args.out, overwrite=args.overwrite)
    return 0 if any(v.get("status") == "ok" for v in res["sources"].values()) else 1


def cmd_fetch(args: argparse.Namespace) -> int:
    ws_idx = WorkspaceIndex(
        _resolve_workspace_root(args.workspace_root),
        args.registry,
        index_config=_resolve_index_config(args.index_config),
    )
    dest = pathlib.Path(args.dest)
    if dest.is_dir() or str(args.dest).endswith(("/", "\\")):
        parsed = urllib.parse.urlparse(args.url)
        fname = pathlib.Path(urllib.parse.unquote(parsed.path)).name or "downloaded_asset.bin"
        if fname == "content" and "/files/" in parsed.path:
            # Zenodo /api/records/<id>/files/<filename>/content
            parts = [urllib.parse.unquote(p) for p in parsed.path.split("/") if p]
            if len(parts) >= 2 and parts[-1] == "content":
                fname = parts[-2]
        dest = dest / fname

    # Pre-check COD ID if URL is a COD CIF
    cod_m = re.search(r"/cod/(\d{7})\.cif", args.url)
    cod_id = cod_m.group(1) if cod_m else None
    pre_check = ws_idx.check(sha256=args.expected_sha256, cod_id=cod_id, doi=args.doi)
    if pre_check["is_exact_duplicate"] and not args.force_duplicate:
        payload = {
            "command": "fetch",
            "status": "skipped_existing_workspace_duplicate",
            "url": args.url,
            "workspace_check": pre_check,
        }
        _write_output(payload, args.out, overwrite=args.overwrite)
        return 0

    # Multi-mirror fallback automatically if downloading a COD CIF
    urls_to_try = [args.url]
    if cod_id:
        for mirror in COD_MIRRORS:
            cand = f"{mirror}/{cod_id}.cif"
            if cand not in urls_to_try:
                urls_to_try.append(cand)

    dl_res: Dict[str, Any] = {}
    for u in urls_to_try:
        dl_res = download_file_resumable(u, dest, max_bytes=int(args.max_mb * 1024 * 1024))
        if dl_res.get("status") in ("downloaded", "cached_existing_file", "restricted", "rejected_html_landing_or_paywall"):
            break

    if dl_res.get("status") in ("downloaded", "cached_existing_file") and dest.exists():
        sha = dl_res["sha256"]
        if args.expected_sha256 and sha.lower() != args.expected_sha256.lower():
            dl_res["integrity_status"] = "SHA256_MISMATCH"
        else:
            dl_res["integrity_status"] = "SHA256_VERIFIED"
        ftype = detect_file_type(dest)
        dl_res["file_inspection"] = ftype
        dl_res["workspace_check"] = ws_idx.check(sha256=sha, cod_id=cod_id, doi=args.doi)
        if args.verify_cif or ftype.get("detected_type") == "cif_crystal_structure":
            dl_res["cif_physics_audit"] = verify_cif_physics(dest)

    dl_res["command"] = "fetch"
    _write_output(dl_res, args.out, overwrite=args.overwrite)
    return 0 if dl_res.get("status") in ("downloaded", "cached_existing_file") else 1


def cmd_inspect(args: argparse.Namespace) -> int:
    p = pathlib.Path(args.path)
    if not p.exists():
        _write_output({"command": "inspect", "status": "not_found", "path": str(p)}, args.out, overwrite=args.overwrite)
        return 1
    ws_idx = WorkspaceIndex(
        _resolve_workspace_root(args.workspace_root),
        args.registry,
        index_config=_resolve_index_config(args.index_config),
    )
    sha = compute_sha256(p)
    ftype = detect_file_type(p)
    res: Dict[str, Any] = {
        "command": "inspect",
        "status": "ok",
        "path": str(p.resolve()),
        "bytes": p.stat().st_size,
        "sha256": sha,
        "file_inspection": ftype,
        "workspace_check": ws_idx.check(sha256=sha, doi=args.doi),
    }
    if args.verify_cif or ftype.get("detected_type") == "cif_crystal_structure":
        res["cif_physics_audit"] = verify_cif_physics(p)
    _write_output(res, args.out, overwrite=args.overwrite)
    return 0


def cmd_register(args: argparse.Namespace) -> int:
    rec = json.loads(pathlib.Path(args.json).read_text(encoding="utf-8"))
    if rec.get("local_path") and pathlib.Path(rec["local_path"]).exists():
        lp = pathlib.Path(rec["local_path"])
        if not rec.get("sha256"):
            rec["sha256"] = compute_sha256(lp)
        if not rec.get("bytes"):
            rec["bytes"] = lp.stat().st_size
        if not rec.get("file_type"):
            rec["file_type"] = detect_file_type(lp).get("detected_type", "")
    ws_idx = WorkspaceIndex(
        _resolve_workspace_root(args.workspace_root),
        args.registry,
        index_config=_resolve_index_config(args.index_config),
    )
    ws_chk = ws_idx.check(sha256=rec.get("sha256"), doi=rec.get("doi"))
    if ws_chk["is_isolated_holdout_or_revealed_benchmark"]:
        rec["isolation_zone"] = "ISOLATED_LOCKED_OR_REVEALED_BENCHMARK_NO_TRAIN"
    res = upsert_registry_record(
        registry_jsonl=pathlib.Path(args.registry),
        record=rec,
        export_csv=pathlib.Path(args.csv) if args.csv else None,
    )
    res["command"] = "register"
    res["workspace_check"] = ws_chk
    _write_output(res, args.out, overwrite=args.overwrite)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="discover.py",
        description="Scientific Discovery Skill v1.0.0 — Multi-source literature, crystal structure, and experimental data discovery & governance CLI.",
    )
    sub = p.add_subparsers(dest="subcommand", required=True)

    def add_common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--cache-dir", help="SQLite HTTP cache directory")
        sp.add_argument("--workspace-root", help="Optional user workspace root for SHA-256 deduplication & holdout isolation")
        sp.add_argument("--index-config", help="Optional JSON config file specifying manifests and holdout isolation lists")
        sp.add_argument("--registry", help="Optional path to knowledge_asset_registry.jsonl")
        sp.add_argument("--out", help="Write JSON output to file instead of stdout")
        sp.add_argument("--overwrite", action="store_true", help="Allow overwriting --out if it already exists")

    sp_pre = sub.add_parser("preflight", help="Check Python, pymatgen, cache DB, API keys, and workspace dedup index")
    add_common(sp_pre)

    sp_s = sub.add_parser("search", help="Search academic literature, scientific repositories, and crystal databases")
    sp_s.add_argument("query", nargs="?", default="", help="Keyword, boolean expression, formula, or DOI query")
    sp_s.add_argument("--sources", default=DEFAULT_LITERATURE_AND_DATA_SOURCES, help="Comma-separated adapter list")
    sp_s.add_argument("--limit", type=int, default=10, help="Max results per source (1-100)")
    sp_s.add_argument("--title", help="Title filter (Crossref/OpenAlex)")
    sp_s.add_argument("--author", help="Author filter (Crossref/OpenAlex)")
    sp_s.add_argument("--doi", help="Exact DOI lookup")
    sp_s.add_argument("--elements", help="Required chemical elements, e.g. 'Pb,Zr,Ti,O' or 'K,Na,Nb,O' (COD/MP)")
    sp_s.add_argument("--exclude-elements", help="Excluded chemical elements, e.g. 'C,H' (COD)")
    sp_s.add_argument("--strict-elements", type=int, help="Exact number of distinct chemical elements (COD/MP)")
    sp_s.add_argument("--formula", help="Hill chemical formula, e.g. 'La2 O7 Zr2' (COD)")
    sp_s.add_argument("--sg", type=int, help="Space group IT number 1-230 (COD)")
    sp_s.add_argument("--no-cache", action="store_true", help="Bypass local SQLite read cache")
    add_common(sp_s)

    sp_t = sub.add_parser("trace", help="Bidirectionally trace a DOI across papers, supplements, datasets, and CIFs")
    sp_t.add_argument("doi", help="Target paper or dataset DOI")
    sp_t.add_argument("--depth", type=int, default=1, help="Bounded recursion depth (1 or 2)")
    sp_t.add_argument("--max-related", type=int, default=6, help="Max related DOIs to expand when depth > 1")
    sp_t.add_argument("--no-cache", action="store_true", help="Bypass local SQLite read cache")
    add_common(sp_t)

    sp_f = sub.add_parser("fetch", help="Legally download a scientific file with resume, SHA-256, type check, and dedup")
    sp_f.add_argument("url", help="Direct HTTPS/HTTP file URL")
    sp_f.add_argument("--dest", required=True, help="Destination file path or directory")
    sp_f.add_argument("--doi", help="Associated source DOI for provenance & benchmark isolation check")
    sp_f.add_argument("--expected-sha256", help="Optional expected SHA-256 hash")
    sp_f.add_argument("--max-mb", type=float, default=250.0, help="Maximum allowed download size in MiB")
    sp_f.add_argument("--verify-cif", action="store_true", help="Run pymatgen crystallographic check if CIF")
    sp_f.add_argument("--force-duplicate", action="store_true", help="Download even if SHA-256/COD ID exists in workspace")
    add_common(sp_f)

    sp_i = sub.add_parser("inspect", help="Inspect local file format, SHA-256, workspace dedup status, and CIF physics")
    sp_i.add_argument("path", help="Local file path to inspect")
    sp_i.add_argument("--doi", help="Associated DOI for benchmark isolation check")
    sp_i.add_argument("--verify-cif", action="store_true", help="Run pymatgen crystallographic check if CIF")
    add_common(sp_i)

    sp_r = sub.add_parser("register", help="Upsert a verified Class A/B/C/D asset record into the structured registry")
    sp_r.add_argument("--json", required=True, help="JSON file containing asset metadata record")
    sp_r.add_argument("--csv", help="Optional synchronized CSV ledger output path")
    add_common(sp_r)
    return p


def _run_legacy_cli(argv: List[str]) -> int:
    p = argparse.ArgumentParser(prog="discover.py")
    p.add_argument("query")
    p.add_argument("--sources", default="crossref,openalex,zenodo,datacite,europepmc,figshare,dryad")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--trace", action="store_true")
    p.add_argument("--depth", type=int, default=1)
    p.add_argument("--cache-dir")
    p.add_argument("--no-cache", action="store_true")
    p.add_argument("--out")
    p.add_argument("--overwrite", action="store_true")
    a = p.parse_args(argv)
    cache = DiskCache(_resolve_default_cache_dir(a.cache_dir))
    use_cache = not a.no_cache
    n = max(1, min(50, a.limit))
    if a.trace:
        result = trace(a.query, cache=cache, use_cache=use_cache, depth=a.depth)
    else:
        srcs = [s.strip() for s in a.sources.split(",") if s.strip()]
        result = {
            "query": a.query,
            "sources": run_parallel({s: (lambda s=s: search(s, a.query, n, cache=cache, use_cache=use_cache)) for s in srcs}),
        }
    _write_output(result, a.out, overwrite=a.overwrite)
    return 0 if any(x.get("status") == "ok" for x in result["sources"].values()) else 1


def main(argv: Optional[List[str]] = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] not in SUBCOMMANDS and args_list[0] not in ("-h", "--help"):
        return _run_legacy_cli(args_list)

    parser = build_parser()
    args = parser.parse_args(args_list)
    if args.subcommand == "preflight":
        return cmd_preflight(args)
    if args.subcommand == "search":
        return cmd_search(args)
    if args.subcommand == "trace":
        return cmd_trace(args)
    if args.subcommand == "fetch":
        return cmd_fetch(args)
    if args.subcommand == "inspect":
        return cmd_inspect(args)
    if args.subcommand == "register":
        if not args.registry:
            parser.error("register requires --registry <path/to/knowledge_asset_registry.jsonl>")
        return cmd_register(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
