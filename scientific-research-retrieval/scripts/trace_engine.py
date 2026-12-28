"""Bidirectional Paper <-> Dataset / Supplement / CIF trace engine with bounded recursive expansion."""
from __future__ import annotations

import concurrent.futures
import re
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from adapters import (
    is_valid_doi,
    normalize_doi,
    search_cod,
    search_datacite,
    search_europepmc,
    search_figshare,
    search_materials_cloud,
    search_mendeley_data,
    search_openalex,
    search_semanticscholar,
    search_unpaywall,
    search_zenodo,
)
from core_http import AccessRestrictedError, DiskCache, get_contact_email, http_request_bytes, http_request_json

DOI_EXTRACT_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>\]\)]+)", flags=re.I)


def safe_call(fn: Callable[[], Any]) -> Dict[str, Any]:
    try:
        return {"status": "ok", "data": fn()}
    except AccessRestrictedError as e:
        return {"status": "restricted", "reason": e.reason, "http_status": e.http_status}
    except Exception as e:
        msg = str(e).split("?")[0]
        return {"status": "error", "error": f"{type(e).__name__}: {msg}"}


def run_parallel(jobs: Dict[str, Callable[[], Any]], max_workers: int = 5) -> Dict[str, Dict[str, Any]]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {name: pool.submit(safe_call, fn) for name, fn in jobs.items()}
        return {name: fut.result() for name, fut in futures.items()}


def _clean_extracted_doi(raw: str) -> str:
    s = normalize_doi(raw).rstrip(".,;:)]}>\"'")
    return s


def _extract_springer_esm_links(doi_str: str, cache: Optional[DiskCache], use_cache: bool) -> List[Dict[str, Any]]:
    """Discover public Electronic Supplementary Material / Source Data links on open Springer Nature articles."""
    if not (doi_str.startswith("10.1038/") or doi_str.startswith("10.1007/")):
        return []
    url = f"https://doi.org/{urllib.parse.quote(doi_str, safe='/')}"
    try:
        raw, _ = http_request_bytes(url, cache=cache, use_cache=use_cache, timeout=18.0, max_retries=2)
    except Exception:
        return []
    html = raw.decode("utf-8", errors="replace")
    found = []
    seen = set()
    for m in re.finditer(r"https://static-content\.springer\.com/esm/[^\s\"'<>]+", html):
        u = m.group(0).rstrip(".,;\"'")
        if u not in seen:
            seen.add(u)
            fname = u.rsplit("/", 1)[-1]
            kind = "source_data_candidate" if ("MOESM3" in fname or fname.endswith((".xlsx", ".xls", ".zip", ".rar", ".csv"))) else "supplement_candidate"
            found.append({"url": u, "filename": fname, "kind": kind})
    return found


def _fetch_europepmc_supplements(pmcid: str, cache: Optional[DiskCache], use_cache: bool) -> List[Dict[str, Any]]:
    if not pmcid:
        return []
    url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/supplementaryFiles"
    try:
        raw, _ = http_request_bytes(url, cache=cache, use_cache=use_cache, timeout=18.0, max_retries=2)
    except Exception:
        return []
    txt = raw.decode("utf-8", errors="replace")
    out = []
    for m in re.finditer(r"https?://[^\s\"'<>]+", txt):
        u = m.group(0)
        if any(u.lower().endswith(ext) for ext in (".cif", ".zip", ".xlsx", ".xls", ".csv", ".txt", ".xy", ".dat", ".pdf", ".docx", ".rar", ".gz")):
            out.append({"url": u, "kind": "europepmc_supplement_file"})
    return out


def trace_single_doi(
    target_doi: str,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
    include_publisher_esm: bool = True,
) -> Dict[str, Any]:
    d = normalize_doi(target_doi)
    if not is_valid_doi(d):
        raise ValueError(f"Invalid DOI: {target_doi!r}")
    q_doi = urllib.parse.quote(d, safe="/")

    jobs: Dict[str, Callable[[], Any]] = {
        "crossref": lambda: http_request_json(
            f"https://api.crossref.org/works/{q_doi}",
            params={"mailto": get_contact_email()},
            cache=cache,
            use_cache=use_cache,
        )[0].get("message", {}),
        "openalex": lambda: search_openalex("", doi=d, cache=cache, use_cache=use_cache),
        "semanticscholar": lambda: search_semanticscholar("", doi=d, cache=cache, use_cache=use_cache),
        "unpaywall": lambda: search_unpaywall(d, cache=cache, use_cache=use_cache),
        "europepmc": lambda: search_europepmc("", doi=d, cache=cache, use_cache=use_cache),
        "datacite_record": lambda: search_datacite("", doi=d, cache=cache, use_cache=use_cache),
        "datacite_related": lambda: search_datacite(
            f'relatedIdentifiers.relatedIdentifier:"{d}"',
            limit=30,
            raw_query=True,
            cache=cache,
            use_cache=use_cache,
        ),
        "zenodo_related": lambda: search_zenodo(f'"{d}"', limit=20, cache=cache, use_cache=use_cache),
    }

    # Direct repository hydration when the DOI itself is a repository deposit
    if d.startswith("10.5281/zenodo."):
        jobs["zenodo_direct"] = lambda: search_zenodo(d, limit=5, cache=cache, use_cache=use_cache)
    elif d.startswith("10.17632/"):
        ds_id = d.split("/", 1)[1].split(".", 1)[0]
        jobs["mendeley_direct"] = lambda: search_mendeley_data(ds_id, limit=5, cache=cache, use_cache=use_cache)
    elif "materialscloud" in d:
        jobs["materials_cloud_direct"] = lambda: search_materials_cloud(d, limit=5, cache=cache, use_cache=use_cache)
    elif "figshare" in d:
        jobs["figshare_direct"] = lambda: search_figshare(d, limit=5, cache=cache, use_cache=use_cache)

    sources = run_parallel(jobs, max_workers=6)

    candidates: List[Dict[str, Any]] = []
    related_dois: List[Dict[str, str]] = []
    seen_urls: Set[str] = set()
    seen_rel_dois: Set[str] = set()

    def add_candidate(
        url: Optional[str],
        source: str,
        kind: str,
        license_meta: Any = None,
        filename: Optional[str] = None,
        bytes_est: Optional[int] = None,
        checksum: Optional[str] = None,
        related_doi: Optional[str] = None,
    ) -> None:
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            return
        if url in seen_urls:
            return
        seen_urls.add(url)
        candidates.append(
            {
                "url": url,
                "source": source,
                "kind": kind,
                "filename": filename,
                "bytes": bytes_est,
                "upstream_checksum": checksum,
                "related_doi": related_doi,
                "license_metadata": license_meta,
                "review_required": True,
            }
        )

    def add_related_doi(rel_d: Optional[str], relation_type: str, via_source: str) -> None:
        if not rel_d:
            return
        nd = _clean_extracted_doi(rel_d)
        if not is_valid_doi(nd) or nd == d or nd in seen_rel_dois:
            return
        seen_rel_dois.add(nd)
        related_dois.append({"doi": nd, "relation": relation_type, "source": via_source})
        add_candidate(f"https://doi.org/{nd}", via_source, f"related_doi:{relation_type}", related_doi=nd)

    # 1. Crossref links, licenses, and bidirectional relations
    cr = sources.get("crossref", {}).get("data") or {}
    if isinstance(cr, dict):
        cr_lic = [lic.get("URL") for lic in (cr.get("license") or []) if isinstance(lic, dict) and lic.get("URL")]
        for lnk in (cr.get("link") or []):
            if isinstance(lnk, dict):
                add_candidate(lnk.get("URL"), "crossref", "fulltext_candidate", cr_lic)
        for rel_type, rows in (cr.get("relation") or {}).items():
            if isinstance(rows, list):
                for r_item in rows:
                    if isinstance(r_item, dict) and r_item.get("id-type") == "doi" and r_item.get("id"):
                        add_related_doi(r_item["id"], rel_type, "crossref")

    # 2. OpenAlex OA locations & abstract DOI mentions
    for oa_item in (sources.get("openalex", {}).get("data") or []):
        if isinstance(oa_item, dict):
            lics = oa_item.get("licenses")
            for u in (oa_item.get("candidate_links") or []):
                add_candidate(u, "openalex", "oa_candidate", lics)
            for m in DOI_EXTRACT_RE.findall(oa_item.get("abstract") or ""):
                add_related_doi(m, "mentioned_in_abstract", "openalex")

    # 3. Semantic Scholar OA PDF
    for s2_item in (sources.get("semanticscholar", {}).get("data") or []):
        if isinstance(s2_item, dict) and s2_item.get("oa_url"):
            add_candidate(s2_item["oa_url"], "semanticscholar", "oa_pdf_candidate", s2_item.get("licenses"))

    # 4. Unpaywall OA locations
    for upw in (sources.get("unpaywall", {}).get("data") or []):
        if isinstance(upw, dict):
            for loc in (upw.get("oa_locations") or []):
                if isinstance(loc, dict):
                    add_candidate(
                        loc.get("url_for_pdf") or loc.get("url"),
                        "unpaywall",
                        "oa_candidate",
                        loc.get("license"),
                    )

    # 5. Europe PMC fulltext & supplementary files
    for epmc in (sources.get("europepmc", {}).get("data") or []):
        if isinstance(epmc, dict):
            lics = epmc.get("licenses")
            for u in (epmc.get("candidate_links") or []):
                add_candidate(u, "europepmc", "fulltext_or_suppl_endpoint", lics)
            if epmc.get("pmcid") and epmc.get("has_suppl"):
                for sf in _fetch_europepmc_supplements(epmc["pmcid"], cache=cache, use_cache=use_cache):
                    add_candidate(sf["url"], "europepmc", sf["kind"], lics)

    # 6. DataCite direct record (crucial for Dataset -> Paper reverse tracing!)
    for dc_rec in (sources.get("datacite_record", {}).get("data") or []):
        if isinstance(dc_rec, dict):
            lics = dc_rec.get("licenses")
            for u in (dc_rec.get("candidate_links") or []):
                add_candidate(u, "datacite_record", "dataset_landing_or_content", lics, related_doi=dc_rec.get("doi"))
            for rel in (dc_rec.get("related_identifiers") or []):
                if isinstance(rel, dict):
                    rtype = rel.get("relationType") or "related"
                    rid = rel.get("relatedIdentifier")
                    id_type = (rel.get("relatedIdentifierType") or "").upper()
                    if id_type == "DOI" and rid:
                        add_related_doi(rid, rtype, "datacite_record")
                    elif isinstance(rid, str) and rid.startswith("https://"):
                        add_candidate(rid, "datacite_record", f"related_url:{rtype}", lics)

    # 7. DataCite reverse related datasets (Paper -> Datasets)
    for dc_rel in (sources.get("datacite_related", {}).get("data") or []):
        if isinstance(dc_rel, dict):
            r_doi = dc_rel.get("doi")
            lics = dc_rel.get("licenses")
            if r_doi:
                add_related_doi(r_doi, "datacite_linked_dataset", "datacite_related")
            for u in (dc_rel.get("candidate_links") or []):
                add_candidate(u, "datacite_related", "related_dataset_candidate", lics, related_doi=r_doi)

    # 8. Zenodo direct & related records (with exact downloadable file metadata!)
    for z_key in ("zenodo_direct", "zenodo_related"):
        for z_rec in (sources.get(z_key, {}).get("data") or []):
            if isinstance(z_rec, dict):
                z_doi = z_rec.get("doi")
                lics = z_rec.get("licenses")
                if z_doi and z_doi != d:
                    add_related_doi(z_doi, "zenodo_record", z_key)
                if z_rec.get("conceptdoi") and z_rec["conceptdoi"] != d:
                    add_related_doi(z_rec["conceptdoi"], "zenodo_concept_doi", z_key)
                for rel in (z_rec.get("related_identifiers") or []):
                    if isinstance(rel, dict) and (rel.get("scheme") or "").lower() == "doi":
                        add_related_doi(rel.get("identifier"), rel.get("relation") or "zenodo_related", z_key)
                for f in (z_rec.get("files") or []):
                    add_candidate(
                        f.get("download_url"),
                        "zenodo",
                        "repository_file_candidate",
                        lics,
                        filename=f.get("filename"),
                        bytes_est=f.get("bytes"),
                        checksum=f.get("checksum"),
                        related_doi=z_doi,
                    )

    # 9. Mendeley / Figshare / Materials Cloud direct file hydration
    for d_key, src_label in (
        ("mendeley_direct", "mendeley_data"),
        ("figshare_direct", "figshare"),
        ("materials_cloud_direct", "materials_cloud"),
    ):
        for rec in (sources.get(d_key, {}).get("data") or []):
            if isinstance(rec, dict):
                lics = rec.get("licenses")
                for f in (rec.get("files") or []):
                    add_candidate(
                        f.get("download_url"),
                        src_label,
                        "repository_file_candidate",
                        lics,
                        filename=f.get("filename"),
                        bytes_est=f.get("bytes"),
                        checksum=f.get("checksum"),
                        related_doi=rec.get("doi"),
                    )

    # 10. COD crystal structure cross-reference by paper DOI
    cod_res = safe_call(lambda: search_cod(query=d, limit=20, cache=cache, use_cache=use_cache))
    sources["cod_by_doi"] = cod_res
    for c_item in (cod_res.get("data") or []):
        if isinstance(c_item, dict) and normalize_doi(c_item.get("doi")) == d:
            add_candidate(
                c_item.get("cif_url"),
                "cod",
                "cod_cif_candidate",
                c_item.get("licenses"),
                filename=f"COD_{c_item.get('cod_id')}.cif",
                related_doi=d,
            )

    # 11. Springer Nature public ESM / Source Data links
    if include_publisher_esm and (d.startswith("10.1038/") or d.startswith("10.1007/")):
        esm_links = _extract_springer_esm_links(d, cache=cache, use_cache=use_cache)
        sources["publisher_esm"] = {"status": "ok", "data": esm_links}
        oa_lic = None
        for upw in (sources.get("unpaywall", {}).get("data") or []):
            if isinstance(upw, dict) and upw.get("licenses"):
                oa_lic = upw["licenses"]
        for esm in esm_links:
            add_candidate(
                esm["url"],
                "springer_nature_esm",
                esm["kind"],
                oa_lic,
                filename=esm.get("filename"),
                related_doi=d,
            )

    return {
        "doi": d,
        "sources": sources,
        "related_dois": related_dois,
        "candidates": candidates,
        "note": "Candidates are not verified sample-level evidence; inspect actual license, sample identity, radiation/wavelength, and holdout isolation before downstream use.",
    }


def trace_recursive(
    seed_doi: str,
    depth: int = 1,
    max_related_dois: int = 6,
    cache: Optional[DiskCache] = None,
    use_cache: bool = True,
) -> Dict[str, Any]:
    """Trace a DOI and optionally follow discovered dataset/supplement/parent DOIs up to bounded depth."""
    root = trace_single_doi(seed_doi, cache=cache, use_cache=use_cache)
    if depth <= 1:
        root["recursion_depth"] = 1
        root["expanded_related_traces"] = {}
        return root

    visited: Set[str] = {root["doi"]}
    frontier: List[str] = []
    # Prioritize dataset/supplement relations over generic citations
    priority_rels = ("supplement", "dataset", "zenodo", "datacite", "part", "version", "source")
    sorted_rels = sorted(
        root.get("related_dois") or [],
        key=lambda r: 0 if any(p in (r.get("relation") or "").lower() for p in priority_rels) else 1,
    )
    for item in sorted_rels:
        rd = item["doi"]
        if rd not in visited:
            visited.add(rd)
            frontier.append(rd)
        if len(frontier) >= max_related_dois:
            break

    expanded: Dict[str, Any] = {}
    seen_urls = {c["url"] for c in root["candidates"]}
    for rd in frontier:
        sub = trace_single_doi(rd, cache=cache, use_cache=use_cache, include_publisher_esm=False)
        expanded[rd] = {
            "doi": rd,
            "candidate_count": len(sub["candidates"]),
            "related_dois": sub["related_dois"],
            "candidates": sub["candidates"],
        }
        for c in sub["candidates"]:
            if c["url"] not in seen_urls:
                seen_urls.add(c["url"])
                c_copy = dict(c)
                c_copy["discovered_via_hop_doi"] = rd
                root["candidates"].append(c_copy)

    root["recursion_depth"] = depth
    root["expanded_related_traces"] = expanded
    return root
