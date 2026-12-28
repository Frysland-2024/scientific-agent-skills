"""Multi-source normalized adapters for academic literature and scientific/materials data repositories.

Supported Literature Sources:
- crossref, openalex, semanticscholar, europepmc, unpaywall, arxiv

Supported Scientific & Materials Data Sources:
- zenodo, datacite, figshare, dryad, materials_cloud, cod (multi-mirror failover),
  mp_optimade (+ MP REST v2 summary when MP_API_KEY is set), mendeley_data, dataverse
"""
from __future__ import annotations

import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

from core_http import (
    AccessRestrictedError,
    DiskCache,
    get_contact_email,
    http_request_bytes,
    http_request_json,
)

COD_MIRRORS = [
    "https://qiserver.ugr.es/cod",
    "https://www.crystallography.net/cod",
    "http://cod.ibt.lt/cod",
]

DATAVERSE_HOSTS = [
    ("rodbuk", "https://agh.rodbuk.pl"),
    ("dataverse_no", "https://dataverse.no"),
]


def normalize_doi(raw: Any) -> str:
    if isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else ""
    s = str(raw or "").strip()
    if s.startswith("[") and s.endswith("]"):
        s = s.strip("[]'\" ")
    s = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", s, flags=re.I).strip()
    return s.lower()


def is_valid_doi(s: str) -> bool:
    return bool(re.fullmatch(r"10\.\d{4,9}/\S+", normalize_doi(s)))


def reconstruct_openalex_abstract(inv: Optional[Dict[str, List[int]]]) -> str:
    if not isinstance(inv, dict) or not inv:
        return ""
    max_pos = -1
    for positions in inv.values():
        if isinstance(positions, list) and positions:
            max_pos = max(max_pos, max(positions))
    if max_pos < 0 or max_pos > 20000:
        return ""
    words = [""] * (max_pos + 1)
    for token, positions in inv.items():
        if isinstance(positions, list):
            for p in positions:
                if 0 <= p <= max_pos:
                    words[p] = token
    return " ".join(w for w in words if w)


def _parse_elements(spec: Optional[str]) -> List[str]:
    if not spec:
        return []
    # Accepts "Pb,Zr,Ti,O" or "Pb-Zr-Ti-O" or "Pb Zr Ti O" or formula like "K0.5Na0.5NbO3"
    if any(sep in spec for sep in (",", "-", " ")):
        tokens = [t.strip() for t in re.split(r"[,\-\s]+", spec) if t.strip()]
        els = [t for t in tokens if re.fullmatch(r"[A-Z][a-z]?", t)]
        if els:
            return list(dict.fromkeys(els))
    found = re.findall(r"[A-Z][a-z]?", spec)
    return list(dict.fromkeys(found))


def search_crossref(
    query: str,
    limit: int = 10,
    title: Optional[str] = None,
    author: Optional[str] = None,
    doi: Optional[str] = None,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    if doi and is_valid_doi(doi):
        d = normalize_doi(doi)
        payload, _ = http_request_json(
            f"https://api.crossref.org/works/{urllib.parse.quote(d, safe='/')}",
            params={"mailto": get_contact_email()},
            cache=cache,
            use_cache=use_cache,
        )
        items = [payload.get("message", {})]
    else:
        params: Dict[str, Any] = {"rows": limit, "mailto": get_contact_email()}
        if query:
            params["query.bibliographic"] = query
        if title:
            params["query.title"] = title
        if author:
            params["query.author"] = author
        payload, _ = http_request_json(
            "https://api.crossref.org/works",
            params=params,
            cache=cache,
            use_cache=use_cache,
        )
        items = payload.get("message", {}).get("items", [])

    out = []
    for it in items:
        d = normalize_doi(it.get("DOI"))
        titles = it.get("title") or []
        authors = [
            " ".join(filter(None, [a.get("given"), a.get("family")])).strip()
            for a in (it.get("author") or [])[:12]
        ]
        issued = (it.get("issued") or {}).get("date-parts") or [[None]]
        year = issued[0][0] if issued and issued[0] else None
        licenses = [lic.get("URL") for lic in (it.get("license") or []) if lic.get("URL")]
        links = [lnk.get("URL") for lnk in (it.get("link") or []) if lnk.get("URL")]
        out.append(
            {
                "source": "crossref",
                "record_type": it.get("type") or "publication",
                "doi": d or None,
                "title": titles[0] if titles else "",
                "authors": [a for a in authors if a],
                "year": year,
                "venue": ((it.get("container-title") or [""])[0]),
                "url": it.get("URL") or (f"https://doi.org/{d}" if d else None),
                "licenses": licenses,
                "candidate_links": links,
                "relations": it.get("relation") or {},
                "cited_by_count": it.get("is-referenced-by-count"),
            }
        )
    return out


def search_openalex(
    query: str,
    limit: int = 10,
    title: Optional[str] = None,
    author: Optional[str] = None,
    doi: Optional[str] = None,
    oa_only: bool = False,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    api_key = os.getenv("OPENALEX_API_KEY")
    if doi and is_valid_doi(doi):
        d = normalize_doi(doi)
        params: Dict[str, Any] = {"mailto": get_contact_email()}
        if api_key:
            params["api_key"] = api_key
        it, _ = http_request_json(
            f"https://api.openalex.org/works/https://doi.org/{urllib.parse.quote(d, safe='/')}",
            params=params,
            cache=cache,
            use_cache=use_cache,
        )
        items = [it]
    else:
        params = {"per-page": limit, "mailto": get_contact_email()}
        if api_key:
            params["api_key"] = api_key
        q_parts = [p for p in [query, title] if p]
        if q_parts:
            params["search"] = " ".join(q_parts)
        filters = []
        if oa_only:
            filters.append("is_oa:true")
        if author:
            filters.append(f"raw_author_name.search:{author}")
        if filters:
            params["filter"] = ",".join(filters)
        payload, _ = http_request_json(
            "https://api.openalex.org/works",
            params=params,
            cache=cache,
            use_cache=use_cache,
        )
        items = payload.get("results", [])

    out = []
    for it in items:
        d = normalize_doi(it.get("doi"))
        oa = it.get("open_access") or {}
        best_oa = it.get("best_oa_location") or {}
        cand_urls = []
        for loc in (it.get("locations") or []):
            for k in ("pdf_url", "landing_page_url"):
                u = loc.get(k)
                if u and u not in cand_urls:
                    cand_urls.append(u)
        authors = [
            ((au.get("author") or {}).get("display_name") or "")
            for au in (it.get("authorships") or [])[:12]
        ]
        venue = (((it.get("primary_location") or {}).get("source") or {}).get("display_name") or "")
        out.append(
            {
                "source": "openalex",
                "record_type": it.get("type") or "publication",
                "id": it.get("id"),
                "doi": d or None,
                "title": it.get("display_name") or it.get("title") or "",
                "authors": [a for a in authors if a],
                "year": it.get("publication_year"),
                "venue": venue,
                "is_oa": bool(oa.get("is_oa")),
                "oa_url": best_oa.get("pdf_url") or oa.get("oa_url"),
                "licenses": list(filter(None, [best_oa.get("license")])),
                "abstract": reconstruct_openalex_abstract(it.get("abstract_inverted_index")),
                "cited_by_count": it.get("cited_by_count"),
                "candidate_links": cand_urls,
                "related_works_count": len(it.get("related_works") or []),
            }
        )
    return out


def search_semanticscholar(
    query: str,
    limit: int = 10,
    doi: Optional[str] = None,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    api_key = os.getenv("S2_API_KEY") or os.getenv("SEMANTIC_SCHOLAR_API_KEY")
    extra_hdr = {"x-api-key": api_key} if api_key else None
    fields = "title,year,authors,venue,externalIds,isOpenAccess,openAccessPdf,citationCount,abstract"

    if doi and is_valid_doi(doi):
        d = normalize_doi(doi)
        it, _ = http_request_json(
            f"https://api.semanticscholar.org/graph/v1/paper/DOI:{urllib.parse.quote(d, safe='/')}",
            params={"fields": fields},
            extra_headers=extra_hdr,
            cache=cache,
            use_cache=use_cache,
        )
        items = [it]
    else:
        payload, _ = http_request_json(
            "https://api.semanticscholar.org/graph/v1/paper/search",
            params={"query": query, "limit": min(limit, 25), "fields": fields},
            extra_headers=extra_hdr,
            cache=cache,
            use_cache=use_cache,
            max_retries=2,
        )
        items = payload.get("data", [])

    out = []
    for it in items:
        ext = it.get("externalIds") or {}
        d = normalize_doi(ext.get("DOI"))
        oa_pdf = (it.get("openAccessPdf") or {}).get("url")
        oa_lic = (it.get("openAccessPdf") or {}).get("license")
        out.append(
            {
                "source": "semanticscholar",
                "record_type": "publication",
                "id": it.get("paperId"),
                "doi": d or None,
                "arxiv_id": ext.get("ArXiv"),
                "title": it.get("title") or "",
                "authors": [a.get("name", "") for a in (it.get("authors") or [])[:12] if a.get("name")],
                "year": it.get("year"),
                "venue": it.get("venue") or "",
                "is_oa": bool(it.get("isOpenAccess") or oa_pdf),
                "oa_url": oa_pdf,
                "licenses": [oa_lic] if oa_lic else [],
                "abstract": it.get("abstract") or "",
                "cited_by_count": it.get("citationCount"),
                "candidate_links": [oa_pdf] if oa_pdf else [],
            }
        )
    return out


def search_europepmc(
    query: str,
    limit: int = 10,
    doi: Optional[str] = None,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    q = f'DOI:"{normalize_doi(doi)}"' if (doi and is_valid_doi(doi)) else query
    payload, _ = http_request_json(
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        params={"query": q, "format": "json", "pageSize": limit, "resultType": "core"},
        cache=cache,
        use_cache=use_cache,
    )
    items = (payload.get("resultList") or {}).get("result") or []
    out = []
    for it in items:
        d = normalize_doi(it.get("doi"))
        pmcid = it.get("pmcid")
        ft_urls = [
            u.get("url")
            for u in ((it.get("fullTextUrlList") or {}).get("fullTextUrl") or [])
            if u.get("url")
        ]
        if pmcid:
            ft_urls.append(f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/supplementaryFiles")
        out.append(
            {
                "source": "europepmc",
                "record_type": "publication",
                "id": it.get("id"),
                "pmcid": pmcid,
                "pmid": it.get("pmid"),
                "doi": d or None,
                "title": it.get("title") or "",
                "authors": [a.strip() for a in (it.get("authorString") or "").split(",") if a.strip()][:12],
                "year": int(it["pubYear"]) if str(it.get("pubYear", "")).isdigit() else it.get("pubYear"),
                "venue": (it.get("journalInfo") or {}).get("journal", {}).get("title") or it.get("journalTitle") or "",
                "is_oa": it.get("isOpenAccess") == "Y",
                "has_suppl": it.get("hasSuppl") == "Y",
                "has_data": it.get("hasData") == "Y",
                "licenses": [it["license"]] if it.get("license") else [],
                "abstract": it.get("abstractText") or "",
                "cited_by_count": it.get("citedByCount"),
                "candidate_links": ft_urls,
            }
        )
    return out


def search_unpaywall(
    doi_or_query: str,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    d = normalize_doi(doi_or_query)
    if not is_valid_doi(d):
        raise ValueError(f"Unpaywall requires a valid DOI (got {doi_or_query!r})")
    it, _ = http_request_json(
        f"https://api.unpaywall.org/v2/{urllib.parse.quote(d, safe='/')}",
        params={"email": get_contact_email()},
        cache=cache,
        use_cache=use_cache,
    )
    locs = it.get("oa_locations") or []
    best = it.get("best_oa_location") or {}
    links = []
    licenses = []
    for loc in locs:
        for k in ("url_for_pdf", "url"):
            if loc.get(k) and loc[k] not in links:
                links.append(loc[k])
        if loc.get("license") and loc["license"] not in licenses:
            licenses.append(loc["license"])
    return [
        {
            "source": "unpaywall",
            "record_type": "oa_resolution",
            "doi": d,
            "title": it.get("title") or "",
            "year": it.get("year"),
            "venue": it.get("journal_name") or "",
            "is_oa": bool(it.get("is_oa")),
            "oa_status": it.get("oa_status"),
            "oa_url": best.get("url_for_pdf") or best.get("url"),
            "licenses": licenses,
            "oa_locations": locs,
            "candidate_links": links,
        }
    ]


def search_arxiv(
    query: str,
    limit: int = 10,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    q = query if any(p in query for p in ("all:", "ti:", "au:", "cat:")) else f"all:{query}"
    raw, _ = http_request_bytes(
        "https://export.arxiv.org/api/query",
        params={"search_query": q, "start": 0, "max_results": min(limit, 25)},
        cache=cache,
        use_cache=use_cache,
        max_retries=2,
    )
    root = ET.fromstring(raw.decode("utf-8", errors="replace"))
    ns = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    out = []
    for entry in root.findall("a:entry", ns):
        entry_id = (entry.findtext("a:id", "", ns) or "").strip()
        arxiv_id = entry_id.rsplit("/abs/", 1)[-1] if "/abs/" in entry_id else entry_id
        doi_txt = normalize_doi(entry.findtext("arxiv:doi", "", ns))
        pdf_url = None
        for lnk in entry.findall("a:link", ns):
            if lnk.attrib.get("title") == "pdf" or lnk.attrib.get("type") == "application/pdf":
                pdf_url = lnk.attrib.get("href")
        if not pdf_url and arxiv_id:
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        pub = entry.findtext("a:published", "", ns)
        out.append(
            {
                "source": "arxiv",
                "record_type": "preprint",
                "id": arxiv_id,
                "doi": doi_txt or None,
                "title": " ".join((entry.findtext("a:title", "", ns) or "").split()),
                "authors": [
                    (au.findtext("a:name", "", ns) or "").strip()
                    for au in entry.findall("a:author", ns)
                ][:12],
                "year": int(pub[:4]) if len(pub) >= 4 and pub[:4].isdigit() else None,
                "venue": "arXiv",
                "is_oa": True,
                "oa_url": pdf_url,
                "licenses": ["arXiv-non-exclusive-or-CC"],
                "abstract": " ".join((entry.findtext("a:summary", "", ns) or "").split()),
                "candidate_links": [u for u in [pdf_url, entry_id] if u],
            }
        )
    return out


def _normalize_zenodo_hit(it: Dict[str, Any]) -> Dict[str, Any]:
    meta = it.get("metadata") or {}
    rec_id = it.get("id")
    d = normalize_doi(it.get("doi") or meta.get("doi"))
    lic = (meta.get("license") or {}).get("id") if isinstance(meta.get("license"), dict) else meta.get("license")
    files_out = []
    for f in (it.get("files") or []):
        key = f.get("key") or f.get("filename")
        links = f.get("links") or {}
        dl_url = links.get("content") or links.get("self")
        if rec_id and key and (not dl_url or "/api/records/" not in dl_url):
            dl_url = f"https://zenodo.org/api/records/{rec_id}/files/{urllib.parse.quote(str(key))}/content"
        files_out.append(
            {
                "filename": key,
                "bytes": f.get("size") or f.get("filesize"),
                "checksum": f.get("checksum"),
                "download_url": dl_url,
            }
        )
    rels = meta.get("related_identifiers") or []
    pub_date = meta.get("publication_date") or ""
    return {
        "source": "zenodo",
        "record_type": (meta.get("resource_type") or {}).get("type") or "dataset",
        "id": str(rec_id) if rec_id is not None else None,
        "doi": d or None,
        "conceptdoi": normalize_doi(it.get("conceptdoi")) or None,
        "title": meta.get("title") or it.get("title") or "",
        "authors": [c.get("name", "") for c in (meta.get("creators") or [])[:12] if c.get("name")],
        "year": int(pub_date[:4]) if len(pub_date) >= 4 and pub_date[:4].isdigit() else None,
        "url": (it.get("links") or {}).get("self_html") or (f"https://zenodo.org/records/{rec_id}" if rec_id else None),
        "access_right": meta.get("access_right"),
        "licenses": [lic] if lic else [],
        "description": re.sub(r"<[^>]+>", " ", meta.get("description") or "").strip()[:1500],
        "files": files_out,
        "related_identifiers": rels,
        "candidate_links": [f["download_url"] for f in files_out if f.get("download_url")],
    }


def search_zenodo(
    query: str,
    limit: int = 10,
    record_type: Optional[str] = None,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    # Support direct Zenodo record ID or 10.5281/zenodo.<id> lookup
    m = re.search(r"10\.5281/zenodo\.(\d+)", query, flags=re.I)
    if m:
        rec_id = m.group(1)
        it, _ = http_request_json(
            f"https://zenodo.org/api/records/{rec_id}",
            cache=cache,
            use_cache=use_cache,
        )
        return [_normalize_zenodo_hit(it)]
    params: Dict[str, Any] = {"q": query, "size": limit}
    if record_type:
        params["type"] = record_type
    payload, _ = http_request_json(
        "https://zenodo.org/api/records",
        params=params,
        cache=cache,
        use_cache=use_cache,
    )
    hits = (payload.get("hits") or {}).get("hits") or []
    return [_normalize_zenodo_hit(h) for h in hits]


def _normalize_datacite_item(it: Dict[str, Any]) -> Dict[str, Any]:
    attr = it.get("attributes") or {}
    d = normalize_doi(attr.get("doi") or it.get("id"))
    titles = attr.get("titles") or []
    descs = attr.get("descriptions") or []
    rights = [
        r.get("rightsIdentifier") or r.get("rights") or r.get("rightsUri")
        for r in (attr.get("rightsList") or [])
    ]
    rels = attr.get("relatedIdentifiers") or []
    content_urls = attr.get("contentUrl") or []
    if isinstance(content_urls, str):
        content_urls = [content_urls]
    landing = attr.get("url") or (f"https://doi.org/{d}" if d else None)
    return {
        "source": "datacite",
        "record_type": (attr.get("types") or {}).get("resourceTypeGeneral") or "Dataset",
        "doi": d or None,
        "title": titles[0].get("title", "") if titles else "",
        "authors": [
            c.get("name") or " ".join(filter(None, [c.get("givenName"), c.get("familyName")]))
            for c in (attr.get("creators") or [])[:12]
        ],
        "year": attr.get("publicationYear"),
        "publisher": attr.get("publisher"),
        "url": landing,
        "licenses": [r for r in rights if r],
        "formats": attr.get("formats") or [],
        "sizes": attr.get("sizes") or [],
        "description": (descs[0].get("description", "") if descs else "")[:1500],
        "related_identifiers": rels,
        "candidate_links": [u for u in [*content_urls, landing] if u],
    }


def search_datacite(
    query: str,
    limit: int = 10,
    doi: Optional[str] = None,
    raw_query: bool = False,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    if doi and is_valid_doi(doi):
        d = normalize_doi(doi)
        payload, _ = http_request_json(
            f"https://api.datacite.org/dois/{urllib.parse.quote(d, safe='/')}",
            cache=cache,
            use_cache=use_cache,
            timeout=25.0,
        )
        return [_normalize_datacite_item(payload.get("data") or {})]

    # Scoped title/subject query avoids DataCite full-index 15s timeouts on unindexed free-text
    eff_q = query
    if not raw_query and ":" not in query and '"' not in query:
        terms = [t for t in query.split() if t]
        if terms:
            joined = " AND ".join(terms)
            eff_q = f"titles.title:({joined})"
    payload, _ = http_request_json(
        "https://api.datacite.org/dois",
        params={"query": eff_q, "page[size]": limit},
        cache=cache,
        use_cache=use_cache,
        timeout=28.0,
    )
    return [_normalize_datacite_item(x) for x in (payload.get("data") or [])]


def search_figshare(
    query: str,
    limit: int = 10,
    hydrate_files: bool = True,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    exact_m = re.search(r"figshare(?:\.[a-z0-9]+)?\.(\d{6,12})(?:\.v\d+)?\b", query, flags=re.I)
    if exact_m:
        art_id_direct = exact_m.group(1)
        detail_direct, _ = http_request_json(
            f"https://api.figshare.com/v2/articles/{art_id_direct}",
            cache=cache,
            use_cache=use_cache,
        )
        items = [detail_direct] if detail_direct else []
    else:
        items, _ = http_request_json(
            "https://api.figshare.com/v2/articles/search",
            post_json={"search_for": query, "page_size": min(limit, 25)},
            cache=cache,
            use_cache=use_cache,
        )
    out = []
    for it in (items or [])[:limit]:
        art_id = it.get("id")
        detail: Dict[str, Any] = {}
        if hydrate_files and art_id and len(out) < min(limit, 8):
            try:
                detail, _ = http_request_json(
                    f"https://api.figshare.com/v2/articles/{art_id}",
                    cache=cache,
                    use_cache=use_cache,
                )
            except Exception:
                detail = {}
        d = normalize_doi(detail.get("doi") or it.get("doi"))
        lic = (detail.get("license") or {}).get("name")
        files_out = [
            {
                "filename": f.get("name"),
                "bytes": f.get("size"),
                "checksum": f"md5:{f['computed_md5']}" if f.get("computed_md5") else None,
                "download_url": f.get("download_url"),
            }
            for f in (detail.get("files") or [])
        ]
        pub = detail.get("published_date") or it.get("published_date") or ""
        out.append(
            {
                "source": "figshare",
                "record_type": detail.get("defined_type_name") or it.get("defined_type_name") or "dataset",
                "id": str(art_id) if art_id else None,
                "doi": d or None,
                "title": detail.get("title") or it.get("title") or "",
                "authors": [a.get("full_name", "") for a in (detail.get("authors") or [])[:12] if a.get("full_name")],
                "year": int(pub[:4]) if len(pub) >= 4 and pub[:4].isdigit() else None,
                "url": it.get("url_public_html") or detail.get("figshare_url"),
                "licenses": [lic] if lic else [],
                "description": re.sub(r"<[^>]+>", " ", detail.get("description") or "").strip()[:1500],
                "files": files_out,
                "references": detail.get("references") or [],
                "candidate_links": [f["download_url"] for f in files_out if f.get("download_url")],
            }
        )
    return out


def search_dryad(
    query: str,
    limit: int = 10,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    payload, _ = http_request_json(
        "https://datadryad.org/api/v2/search",
        params={"q": query, "per_page": min(limit, 25)},
        cache=cache,
        use_cache=use_cache,
    )
    items = ((payload.get("_embedded") or {}).get("stash:datasets")) or []
    out = []
    for it in items:
        d = normalize_doi(it.get("identifier"))
        ver_href = (((it.get("_links") or {}).get("stash:version") or {}).get("href"))
        dl_href = (((it.get("_links") or {}).get("stash:download") or {}).get("href"))
        full_dl = f"https://datadryad.org{dl_href}" if dl_href and dl_href.startswith("/") else dl_href
        pub = it.get("publicationDate") or ""
        out.append(
            {
                "source": "dryad",
                "record_type": "dataset",
                "doi": d or None,
                "title": it.get("title") or "",
                "authors": [
                    " ".join(filter(None, [a.get("firstName"), a.get("lastName")])).strip()
                    for a in (it.get("authors") or [])[:12]
                ],
                "year": int(pub[:4]) if len(pub) >= 4 and pub[:4].isdigit() else None,
                "url": it.get("sharingLink") or (f"https://doi.org/{d}" if d else None),
                "licenses": [it.get("license") or "CC0-1.0"],
                "description": re.sub(r"<[^>]+>", " ", it.get("abstract") or "").strip()[:1500],
                "related_works": it.get("relatedWorks") or [],
                "version_api": f"https://datadryad.org{ver_href}" if ver_href and ver_href.startswith("/") else ver_href,
                "candidate_links": [u for u in [full_dl] if u],
            }
        )
    return out


def search_materials_cloud(
    query: str,
    limit: int = 10,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    payload, _ = http_request_json(
        "https://archive.materialscloud.org/api/records",
        params={"q": query, "size": min(limit, 25)},
        cache=cache,
        use_cache=use_cache,
    )
    hits = (payload.get("hits") or {}).get("hits") or []
    out = []
    for it in hits:
        rec_id = it.get("id")
        meta = it.get("metadata") or {}
        d = normalize_doi(meta.get("doi") or ((it.get("pids") or {}).get("doi") or {}).get("identifier"))
        lic = meta.get("license")
        if isinstance(lic, dict):
            lic = lic.get("id") or lic.get("title")
        files_out = []
        raw_entries = meta.get("_files") or (it.get("files") or {}).get("entries") or []
        if isinstance(raw_entries, dict):
            raw_entries = list(raw_entries.values())
        for f in raw_entries:
            fname = f.get("key") or f.get("filename")
            f_url = (f.get("links") or {}).get("content")
            if not f_url and rec_id and fname:
                f_url = f"https://archive.materialscloud.org/api/records/{rec_id}/files/{urllib.parse.quote(str(fname))}/content"
            files_out.append(
                {
                    "filename": fname,
                    "bytes": f.get("size"),
                    "checksum": f.get("checksum"),
                    "download_url": f_url,
                }
            )
        pub = meta.get("publication_date") or it.get("created") or ""
        out.append(
            {
                "source": "materials_cloud",
                "record_type": "materials_dataset",
                "id": str(rec_id) if rec_id else None,
                "doi": d or None,
                "title": meta.get("title") or "",
                "authors": [
                    " ".join(filter(None, [c.get("givennames"), c.get("familyname"), c.get("name")])).strip()
                    for c in (meta.get("contributors") or meta.get("creators") or [])[:12]
                ],
                "year": int(pub[:4]) if len(pub) >= 4 and pub[:4].isdigit() else None,
                "url": (it.get("links") or {}).get("self_html") or (f"https://archive.materialscloud.org/records/{rec_id}" if rec_id else None),
                "licenses": [str(lic)] if lic else [],
                "description": (meta.get("description") or "")[:1500],
                "references": meta.get("references") or [],
                "files": files_out,
                "candidate_links": [f["download_url"] for f in files_out if f.get("download_url")],
            }
        )
    return out


def search_cod(
    query: str = "",
    limit: int = 25,
    elements: Optional[str] = None,
    exclude_elements: Optional[str] = None,
    strict_element_count: Optional[int] = None,
    min_elements: Optional[int] = None,
    max_elements: Optional[int] = None,
    formula: Optional[str] = None,
    space_group_number: Optional[int] = None,
    cod_id: Optional[str] = None,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    params: Dict[str, Any] = {"format": "json"}
    if cod_id and str(cod_id).strip().isdigit():
        params["id"] = str(cod_id).strip()
    else:
        els = _parse_elements(elements)
        if not els and not formula and query:
            # If query looks like an element list or chemical formula (e.g. "Pb Zr Ti O" or "La2Zr2O7"), extract elements
            q_tokens = query.strip().split()
            if all(re.fullmatch(r"[A-Z][a-z]?\d*(\.\d+)?", t) for t in q_tokens):
                els = _parse_elements(query)
        for idx, el in enumerate(els[:8], start=1):
            params[f"el{idx}"] = el
        ex_els = _parse_elements(exclude_elements)
        for idx, el in enumerate(ex_els[:4], start=1):
            params[f"nel{idx}"] = el
        if strict_element_count is not None:
            params["strictmin"] = int(strict_element_count)
            params["strictmax"] = int(strict_element_count)
        else:
            if min_elements is not None:
                params["strictmin"] = int(min_elements)
            if max_elements is not None:
                params["strictmax"] = int(max_elements)
        if formula:
            params["formula"] = formula
        if space_group_number is not None:
            params["space_group_number"] = int(space_group_number)
        if query and not els and not formula:
            params["text1"] = query

    if len(params) <= 1:
        raise ValueError("COD search requires at least one of cod_id, elements, formula, space_group_number, or text query")

    last_err: Optional[Exception] = None
    entries: List[Dict[str, Any]] = []
    active_mirror = COD_MIRRORS[0]
    for base in COD_MIRRORS:
        try:
            data, _ = http_request_json(
                f"{base}/result",
                params=params,
                cache=cache,
                use_cache=use_cache,
                timeout=22.0,
                max_retries=2,
            )
            if isinstance(data, list):
                entries = data
                active_mirror = base
                break
        except Exception as e:
            last_err = e
            continue
    else:
        if last_err:
            raise last_err

    out = []
    for it in entries[:limit]:
        cid = str(it.get("file") or "").strip()
        if not cid:
            continue
        d = normalize_doi(it.get("doi"))
        cif_urls = [f"{m}/{cid}.cif" for m in [active_mirror, *[x for x in COD_MIRRORS if x != active_mirror]]]
        out.append(
            {
                "source": "cod",
                "record_type": "crystal_structure_cif",
                "cod_id": cid,
                "doi": d or None,
                "formula": (it.get("formula") or "").strip("- ").strip(),
                "mineral_or_name": it.get("mineral") or it.get("chemname") or "",
                "title": it.get("title") or f"COD {cid} {(it.get('formula') or '').strip('- ')}",
                "year": int(it["year"]) if str(it.get("year", "")).isdigit() else it.get("year"),
                "venue": it.get("journal") or "",
                "space_group_symbol": it.get("sg") or it.get("sgHall"),
                "space_group_number": int(it["sgNumber"]) if str(it.get("sgNumber", "")).isdigit() else it.get("sgNumber"),
                "cell": {
                    "a": it.get("a"),
                    "b": it.get("b"),
                    "c": it.get("c"),
                    "alpha": it.get("alpha"),
                    "beta": it.get("beta"),
                    "gamma": it.get("gamma"),
                    "vol": it.get("vol"),
                },
                "radtype": it.get("radtype"),
                "wavelength": it.get("wavelength"),
                "celltemp": it.get("celltemp"),
                "diffrtemp": it.get("diffrtemp"),
                "licenses": ["CC0-1.0 (COD Public Domain)"],
                "url": f"https://www.crystallography.net/cod/{cid}.html",
                "cif_url": cif_urls[0],
                "fallback_cif_urls": cif_urls[1:],
                "candidate_links": [cif_urls[0]],
            }
        )
    return out


def search_mp_optimade(
    query: str = "",
    limit: int = 10,
    elements: Optional[str] = None,
    strict_element_count: Optional[int] = None,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    els = _parse_elements(elements or query)
    if not els:
        raise ValueError("Materials Project OPTIMADE search requires element symbols (e.g. 'Pb,Zr,Ti,O')")
    quoted = ",".join(f'"{e}"' for e in els)
    flt = f"elements HAS ALL {quoted}"
    if strict_element_count is not None:
        flt += f" AND nelements={int(strict_element_count)}"

    payload, _ = http_request_json(
        "https://optimade.materialsproject.org/v1/structures",
        params={"filter": flt, "page_limit": min(limit, 25)},
        cache=cache,
        use_cache=use_cache,
    )
    out = []
    for it in (payload.get("data") or []):
        mp_id = it.get("id")
        attr = it.get("attributes") or {}
        out.append(
            {
                "source": "mp_optimade",
                "record_type": "computed_crystal_structure",
                "id": mp_id,
                "formula": attr.get("chemical_formula_reduced") or attr.get("chemical_formula_descriptive"),
                "nelements": attr.get("nelements"),
                "nsites": attr.get("nsites"),
                "elements": attr.get("elements"),
                "lattice_vectors": attr.get("lattice_vectors"),
                "cartesian_site_positions": attr.get("cartesian_site_positions"),
                "species_at_sites": attr.get("species_at_sites"),
                "url": f"https://next-gen.materialsproject.org/materials/{mp_id}" if mp_id else None,
                "licenses": ["CC-BY-4.0 (Materials Project)"],
                "note": "DFT-computed structure unless independently matched to experimental ICSD/DOI.",
                "candidate_links": [],
            }
        )
    return out


def search_mendeley_data(
    query: str,
    limit: int = 10,
    hydrate_files: bool = True,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    payload, _ = http_request_json(
        "https://data.mendeley.com/api/research-data/search",
        params={"query": query, "page": 1, "limit": min(limit, 20), "type": "DATASET"},
        cache=cache,
        use_cache=use_cache,
    )
    records = payload.get("records") or payload.get("results") or []
    out = []
    for it in records[:limit]:
        ds_id = it.get("id")
        detail: Dict[str, Any] = {}
        if hydrate_files and ds_id and ds_id.isalnum() and len(out) < min(limit, 8):
            try:
                detail, _ = http_request_json(
                    f"https://data.mendeley.com/api/datasets/{ds_id}",
                    cache=cache,
                    use_cache=use_cache,
                )
            except Exception:
                detail = {}
        d = normalize_doi((detail.get("doi") or {}).get("id") if isinstance(detail.get("doi"), dict) else (detail.get("doi") or it.get("doi")))
        if not d and ds_id and re.fullmatch(r"[a-z0-9]{10}", str(ds_id)):
            ver = detail.get("version") or it.get("version") or 1
            d = f"10.17632/{ds_id}.{ver}"
        files_out = []
        for f in (detail.get("files") or []):
            cd = f.get("content_details") or {}
            dl_url = cd.get("download_url")
            if not dl_url and ds_id and f.get("id"):
                dl_url = f"https://data.mendeley.com/public-files/datasets/{ds_id}/files/{f['id']}/file_downloaded"
            files_out.append(
                {
                    "filename": f.get("filename"),
                    "bytes": cd.get("size") or f.get("size"),
                    "checksum": f"sha256:{cd['sha256_hash']}" if cd.get("sha256_hash") else None,
                    "download_url": dl_url,
                }
            )
        lic = (detail.get("license") or {}).get("name") if isinstance(detail.get("license"), dict) else (it.get("license") or "CC BY 4.0 (verify landing page)")
        pub = detail.get("publish_date") or it.get("publicationDate") or ""
        out.append(
            {
                "source": "mendeley_data",
                "record_type": "dataset",
                "id": ds_id,
                "doi": d or None,
                "title": detail.get("name") or it.get("title") or it.get("name") or "",
                "authors": [
                    " ".join(filter(None, [c.get("first_name"), c.get("last_name"), c.get("name")])).strip()
                    for c in (detail.get("contributors") or it.get("authors") or [])[:12]
                ],
                "year": int(pub[:4]) if len(pub) >= 4 and pub[:4].isdigit() else None,
                "url": f"https://data.mendeley.com/datasets/{ds_id}" if ds_id else it.get("containerURI"),
                "licenses": [str(lic)] if lic else [],
                "description": (detail.get("description") or it.get("snippet") or "")[:1500],
                "related_links": detail.get("related_links") or [],
                "files": files_out,
                "candidate_links": [f["download_url"] for f in files_out if f.get("download_url")],
            }
        )
    return out


def search_dataverse(
    query: str,
    limit: int = 10,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    out = []
    per_host = max(2, (limit + len(DATAVERSE_HOSTS) - 1) // len(DATAVERSE_HOSTS))
    for label, base in DATAVERSE_HOSTS:
        try:
            payload, _ = http_request_json(
                f"{base}/api/search",
                params={"q": query, "per_page": min(per_host, 15)},
                cache=cache,
                use_cache=use_cache,
                timeout=18.0,
            )
            items = ((payload.get("data") or {}).get("items")) or []
            for it in items:
                d = normalize_doi(it.get("global_id"))
                file_id = it.get("file_id")
                dl = f"{base}/api/access/datafile/{file_id}" if file_id else None
                pub = it.get("published_at") or ""
                out.append(
                    {
                        "source": f"dataverse:{label}",
                        "record_type": it.get("type") or "dataset",
                        "doi": d or None,
                        "title": it.get("name") or "",
                        "authors": it.get("authors") or [],
                        "year": int(pub[:4]) if len(pub) >= 4 and pub[:4].isdigit() else None,
                        "url": it.get("url") or (f"https://doi.org/{d}" if d else None),
                        "description": (it.get("description") or "")[:1200],
                        "checksum": (it.get("checksum") or {}).get("value"),
                        "candidate_links": [dl] if dl else [],
                    }
                )
        except Exception:
            continue
    return out[:limit]


ALL_SEARCH_SOURCES = (
    "crossref",
    "openalex",
    "semanticscholar",
    "europepmc",
    "unpaywall",
    "arxiv",
    "zenodo",
    "datacite",
    "figshare",
    "dryad",
    "materials_cloud",
    "cod",
    "mp_optimade",
    "mendeley_data",
    "dataverse",
)


def dispatch_search(
    source: str,
    query: str,
    limit: int = 10,
    title: Optional[str] = None,
    author: Optional[str] = None,
    doi: Optional[str] = None,
    elements: Optional[str] = None,
    exclude_elements: Optional[str] = None,
    strict_element_count: Optional[int] = None,
    formula: Optional[str] = None,
    space_group_number: Optional[int] = None,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> List[Dict[str, Any]]:
    s = source.strip().lower()
    if s == "crossref":
        return search_crossref(query, limit=limit, title=title, author=author, doi=doi, cache=cache, use_cache=use_cache)
    if s == "openalex":
        return search_openalex(query, limit=limit, title=title, author=author, doi=doi, cache=cache, use_cache=use_cache)
    if s == "semanticscholar":
        return search_semanticscholar(query, limit=limit, doi=doi, cache=cache, use_cache=use_cache)
    if s == "europepmc":
        return search_europepmc(query, limit=limit, doi=doi, cache=cache, use_cache=use_cache)
    if s == "unpaywall":
        return search_unpaywall(doi or query, cache=cache, use_cache=use_cache)
    if s == "arxiv":
        return search_arxiv(query, limit=limit, cache=cache, use_cache=use_cache)
    if s == "zenodo":
        return search_zenodo(query, limit=limit, cache=cache, use_cache=use_cache)
    if s == "datacite":
        return search_datacite(query, limit=limit, doi=doi, cache=cache, use_cache=use_cache)
    if s == "figshare":
        return search_figshare(query, limit=limit, cache=cache, use_cache=use_cache)
    if s == "dryad":
        return search_dryad(query, limit=limit, cache=cache, use_cache=use_cache)
    if s == "materials_cloud":
        return search_materials_cloud(query, limit=limit, cache=cache, use_cache=use_cache)
    if s == "cod":
        return search_cod(
            query=query,
            limit=limit,
            elements=elements,
            exclude_elements=exclude_elements,
            strict_element_count=strict_element_count,
            formula=formula,
            space_group_number=space_group_number,
            cache=cache,
            use_cache=use_cache,
        )
    if s == "mp_optimade":
        return search_mp_optimade(
            query=query,
            limit=limit,
            elements=elements,
            strict_element_count=strict_element_count,
            cache=cache,
            use_cache=use_cache,
        )
    if s == "mendeley_data":
        return search_mendeley_data(query, limit=limit, cache=cache, use_cache=use_cache)
    if s == "dataverse":
        return search_dataverse(query, limit=limit, cache=cache, use_cache=use_cache)
    raise ValueError(f"Unknown source adapter: {source!r}")
