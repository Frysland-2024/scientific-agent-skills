"""File-type identification, SHA-256 verification, configurable deduplication & holdout isolation,
optional lightweight CIF physics checks, and Class A-D asset registry.
"""
from __future__ import annotations

import csv
import hashlib
import json
import pathlib
import re
import time
import zipfile
from typing import Any, Dict, List, Optional, Set, Tuple

from adapters import normalize_doi

ASSET_REGISTRY_COLUMNS = [
    "asset_id",
    "asset_class",
    "material_family",
    "material_composition",
    "crystal_system",
    "space_group_symbol",
    "space_group_number",
    "cell_a",
    "cell_b",
    "cell_c",
    "cell_alpha",
    "cell_beta",
    "cell_gamma",
    "cell_volume",
    "temperature_and_conditions",
    "radiation_wavelength",
    "structure_origin_type",
    "source_platform",
    "doi",
    "source_url",
    "local_path",
    "file_type",
    "bytes",
    "sha256",
    "license",
    "label_provenance",
    "uncertainty_and_caveats",
    "workspace_relation",
    "isolation_zone",
    "recommended_use",
    "registered_utc",
]


def compute_sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with pathlib.Path(path).open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _inspect_numeric_pxrd_text(text: str) -> Optional[Dict[str, Any]]:
    xs: List[float] = []
    for raw_line in text.splitlines()[:4000]:
        line = raw_line.strip()
        if not line or line.startswith(("#", "!", ";", "//", "*", "_")):
            continue
        parts = re.split(r"[\s,;]+", line)
        if len(parts) < 2 or len(parts) > 6:
            continue
        try:
            x = float(parts[0])
            _ = float(parts[1])
            xs.append(x)
        except ValueError:
            continue
    if len(xs) >= 25:
        diffs = [xs[i + 1] - xs[i] for i in range(min(len(xs) - 1, 500)) if xs[i + 1] >= xs[i]]
        if len(diffs) >= 15:
            diffs_sorted = sorted(diffs)
            step = diffs_sorted[len(diffs_sorted) // 2]
            return {
                "n_points_sampled": len(xs),
                "x_min": round(min(xs), 5),
                "x_max": round(max(xs), 5),
                "median_step": round(step, 6),
            }
    return None


def detect_file_type(path: pathlib.Path) -> Dict[str, Any]:
    """Identify true file format using magic bytes, archive directory headers, and scientific content."""
    p = pathlib.Path(path)
    size = p.stat().st_size
    ext = p.suffix.lower()
    with p.open("rb") as f:
        head = f.read(8192)

    if head.startswith(b"%PDF-"):
        return {"detected_type": "pdf_document", "extension": ext, "is_valid_scientific_file": True}

    if head.startswith(b"Rar!\x1a\x07"):
        return {"detected_type": "archive_rar", "extension": ext, "is_valid_scientific_file": True}

    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return {"detected_type": "archive_7z", "extension": ext, "is_valid_scientific_file": True}

    if head.startswith(b"\x1f\x8b"):
        return {"detected_type": "archive_gzip_or_tar_gz", "extension": ext, "is_valid_scientific_file": True}

    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return {"detected_type": "ole2_office_xls_or_doc", "extension": ext, "is_valid_scientific_file": True}

    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(p, "r") as zf:
                names = zf.namelist()
                bad_member = zf.testzip()
                crc_ok = bad_member is None
                names_set = set(names)
                if "xl/workbook.xml" in names_set:
                    dtype = "spreadsheet_xlsx"
                elif "word/document.xml" in names_set:
                    dtype = "document_docx"
                elif "ppt/presentation.xml" in names_set:
                    dtype = "presentation_pptx"
                elif any("MesurementConditions" in n or n.endswith(".ras") for n in names) and ext == ".rasx":
                    dtype = "rigaku_rasx_xrd"
                elif ext == ".brml":
                    dtype = "bruker_brml_xrd"
                else:
                    dtype = "archive_zip"
                ext_counts: Dict[str, int] = {}
                for n in names:
                    if not n.endswith("/"):
                        sub_ext = pathlib.Path(n).suffix.lower() or "<no_ext>"
                        ext_counts[sub_ext] = ext_counts.get(sub_ext, 0) + 1
                return {
                    "detected_type": dtype,
                    "extension": ext,
                    "zip_crc_ok": crc_ok,
                    "member_count": len(names),
                    "member_extensions": ext_counts,
                    "sample_members": names[:25],
                    "is_valid_scientific_file": crc_ok,
                }
        except zipfile.BadZipFile:
            return {"detected_type": "corrupt_zip", "extension": ext, "is_valid_scientific_file": False}

    # Text / structured text inspection
    try:
        with p.open("rb") as f:
            sample_raw = f.read(262144)
        text = sample_raw.decode("utf-8", errors="replace")
    except Exception:
        return {"detected_type": "binary_unknown", "extension": ext, "is_valid_scientific_file": size > 0}

    low = text[:4096].lstrip().lower()
    if low.startswith(("<!doctype html", "<html")) or ("<head>" in low and "<body" in low):
        return {
            "detected_type": "html_landing_or_paywall",
            "extension": ext,
            "is_valid_scientific_file": ext in (".html", ".htm"),
        }

    # CIF check
    if re.search(r"(?m)^data_\S+", text) and any(
        tag in text for tag in ("_cell_length_a", "_symmetry_space_group", "_space_group_name", "_atom_site_")
    ):
        return {"detected_type": "cif_crystal_structure", "extension": ext, "is_valid_scientific_file": True}

    # PANalytical XRDML / XML
    if "<xrdmeasurements" in low or ext == ".xrdml":
        return {"detected_type": "xrdml_diffraction", "extension": ext, "is_valid_scientific_file": True}

    if low.startswith(("{", "[")):
        try:
            json.loads(p.read_text(encoding="utf-8", errors="replace"))
            return {"detected_type": "json_data", "extension": ext, "is_valid_scientific_file": True}
        except Exception:
            pass

    pxrd_meta = _inspect_numeric_pxrd_text(text)
    if pxrd_meta is not None:
        return {
            "detected_type": "pxrd_numeric_pattern",
            "extension": ext,
            "pxrd_profile_summary": pxrd_meta,
            "is_valid_scientific_file": True,
        }

    if ext in (".csv", ".tsv") or ("," in text[:1000] and "\n" in text[:1000]):
        return {"detected_type": "tabular_text", "extension": ext, "is_valid_scientific_file": True}

    if ext == ".raw" and size > 256:
        return {"detected_type": "binary_xrd_raw", "extension": ext, "is_valid_scientific_file": True}

    return {"detected_type": "plain_text_or_other", "extension": ext, "is_valid_scientific_file": size > 0}


def verify_cif_physics(cif_path: pathlib.Path, symprec: float = 0.05) -> Dict[str, Any]:
    """Perform lightweight crystallographic and Bragg physics check on a CIF file.

    Follows pxrd-analysis-skill guardrails:
    - Never modifies the input CIF.
    - Reports parser warnings, partial/disordered occupancies, lattice parameters, space group,
      and top ideal Cu Ka1 Bragg sticks (10-80 deg) explicitly labeled as 'ideal_bragg_sticks'.
    """
    p = pathlib.Path(cif_path)
    txt = p.read_text(encoding="utf-8", errors="replace")

    # Extract embedded metadata from raw CIF headers (DOI, temperature, chemical formula sum)
    doi_m = re.search(r"_(?:journal_paper_doi|publ_section_references)\s+['\"]?(10\.\d{4,9}/\S+?)['\"]?\s", txt, flags=re.I)
    cif_doi = normalize_doi(doi_m.group(1)) if doi_m else None
    temp_m = re.search(r"_(?:diffrn_ambient_temperature|cell_measurement_temperature)\s+([0-9.]+)", txt)
    temp_k = temp_m.group(1) if temp_m else None

    try:
        import warnings
        from pymatgen.analysis.diffraction.xrd import XRDCalculator
        from pymatgen.io.cif import CifParser
        from pymatgen.symmetry.analyzer import SpacegroupAnalyzer

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            parser = CifParser(str(p), occupancy_tolerance=1.02)
            structures = parser.parse_structures(primitive=False, check_occu=False)
        warn_msgs = [str(w.message) for w in caught]
        if hasattr(parser, "warnings") and parser.warnings:
            for w in parser.warnings:
                if w not in warn_msgs:
                    warn_msgs.append(w)

        if not structures:
            return {"status": "invalid_empty_cif", "warnings": warn_msgs}

        st = structures[0]
        lat = st.lattice
        if min(lat.a, lat.b, lat.c) <= 1.0 or lat.volume <= 5.0:
            return {
                "status": "unphysical_lattice",
                "a": lat.a,
                "b": lat.b,
                "c": lat.c,
                "volume": lat.volume,
                "warnings": warn_msgs,
            }

        # Check site occupancies (partial occupancy = solid solution / disordered average structure)
        max_site_occ = 0.0
        has_partial_occ = False
        for site in st.sites:
            tot_occ = float(site.species.num_atoms)
            max_site_occ = max(max_site_occ, tot_occ)
            if abs(tot_occ - 1.0) > 1e-3 or len(site.species.elements) > 1:
                has_partial_occ = True

        if max_site_occ > 1.02:
            return {
                "status": "over_occupied_unphysical_sites",
                "max_site_occupancy": round(max_site_occ, 4),
                "warnings": warn_msgs,
            }

        sga = SpacegroupAnalyzer(st, symprec=symprec)
        cs = sga.get_crystal_system()
        sg_num = int(sga.get_space_group_number())
        sg_sym = sga.get_space_group_symbol()

        # Ideal Cu Ka1 Bragg stick check (10-80 deg)
        calc = XRDCalculator(wavelength="CuKa1")
        pat = calc.get_pattern(st, scaled=True, two_theta_range=(10.0, 80.0))
        peaks = []
        for tt, inten, hkls, d_val in zip(pat.x, pat.y, pat.hkls, pat.d_hkls):
            hkl_strs = [str(h.get("hkl")) for h in hkls]
            peaks.append(
                {
                    "two_theta_cuka1": round(float(tt), 4),
                    "d_angstrom": round(float(d_val), 5),
                    "rel_intensity_pct": round(float(inten), 2),
                    "hkls": hkl_strs,
                }
            )
        top_peaks = sorted(peaks, key=lambda x: x["rel_intensity_pct"], reverse=True)[:6]

        return {
            "status": "verified_ok",
            "engine": "pymatgen",
            "simulation_grade": "ideal_bragg_sticks_cuka1",
            "formula_full": st.composition.formula,
            "formula_reduced": st.composition.reduced_formula,
            "elements": sorted([el.symbol for el in st.composition.elements]),
            "nsites": len(st.sites),
            "has_disordered_or_partial_occupancy": has_partial_occ,
            "max_site_occupancy": round(max_site_occ, 4),
            "crystal_system": cs,
            "space_group_number": sg_num,
            "space_group_symbol": sg_sym,
            "cell": {
                "a": round(float(lat.a), 5),
                "b": round(float(lat.b), 5),
                "c": round(float(lat.c), 5),
                "alpha": round(float(lat.alpha), 4),
                "beta": round(float(lat.beta), 4),
                "gamma": round(float(lat.gamma), 4),
                "volume": round(float(lat.volume), 4),
            },
            "cif_embedded_doi": cif_doi,
            "cif_temperature_K": temp_k,
            "cuka1_reflection_count_10_80": len(peaks),
            "top_cuka1_ideal_sticks": top_peaks,
            "warnings": warn_msgs[:10],
        }
    except ImportError:
        # Fallback header-only extraction if pymatgen is not installed in the caller's Python
        def _tag(name: str) -> Optional[str]:
            m = re.search(rf"{name}\s+['\"]?([^\r\n'\"]+)['\"]?", txt)
            return m.group(1).strip() if m else None

        return {
            "status": "header_parsed_no_pymatgen",
            "engine": "regex_fallback",
            "formula_sum": _tag("_chemical_formula_sum"),
            "space_group_symbol": _tag("_space_group_name_H-M_alt") or _tag("_symmetry_space_group_name_H-M"),
            "space_group_number": _tag("_space_group_IT_number") or _tag("_symmetry_Int_Tables_number"),
            "cell": {
                "a": _tag("_cell_length_a"),
                "b": _tag("_cell_length_b"),
                "c": _tag("_cell_length_c"),
                "alpha": _tag("_cell_angle_alpha"),
                "beta": _tag("_cell_angle_beta"),
                "gamma": _tag("_cell_angle_gamma"),
                "volume": _tag("_cell_volume"),
            },
            "cif_embedded_doi": cif_doi,
            "cif_temperature_K": temp_k,
        }
    except Exception as e:
        return {"status": "parse_error", "error": f"{type(e).__name__}: {e}"}


class WorkspaceIndex:
    """Generic configurable SHA-256, COD-ID, and DOI cross-index for deduplication & holdout isolation.

    Zero private project paths are hardcoded. Users may supply:
    - ``index_config``: path to a JSON file defining ``sha256_manifests`` and ``holdout_receipts``.
    - ``workspace_root``: optional directory containing a ``discovery_index.json`` config file.
    - ``registry_jsonl``: optional JSONL asset ledger produced by ``register``.
    """

    DEFAULT_HOLDOUT_KEYWORDS = (
        "RESERVED FINAL",
        "DO NOT OPEN OR TRAIN",
        "REVEALED",
        "NEVER TUNE",
        "NOT FOR FURTHER TUNING",
        "HOLDOUT",
        "TEST_ONLY",
        "NO_TRAIN",
    )

    def __init__(
        self,
        workspace_root: Optional[pathlib.Path] = None,
        registry_jsonl: Optional[pathlib.Path] = None,
        index_config: Optional[pathlib.Path] = None,
    ) -> None:
        self.sha_map: Dict[str, Dict[str, str]] = {}
        self.cod_map: Dict[str, Dict[str, str]] = {}
        self.doi_map: Dict[str, List[Dict[str, str]]] = {}

        if index_config and pathlib.Path(index_config).exists():
            cfg_p = pathlib.Path(index_config)
            self._load_index_config(cfg_p, base_dir=cfg_p.parent)

        if workspace_root and pathlib.Path(workspace_root).exists():
            ws_p = pathlib.Path(workspace_root)
            ws_cfg = ws_p / "discovery_index.json"
            if ws_cfg.exists() and (not index_config or pathlib.Path(index_config).resolve() != ws_cfg.resolve()):
                self._load_index_config(ws_cfg, base_dir=ws_p)

        if registry_jsonl and pathlib.Path(registry_jsonl).exists():
            self._load_registry(pathlib.Path(registry_jsonl))

    def _add_doi(self, d: Optional[str], info: Dict[str, str]) -> None:
        nd = normalize_doi(d)
        if nd:
            self.doi_map.setdefault(nd, []).append(info)

    def _resolve_entry_path(self, raw_path: str, base_dir: pathlib.Path) -> pathlib.Path:
        p = pathlib.Path(raw_path)
        return p if p.is_absolute() else (base_dir / p)

    def _load_index_config(self, cfg_path: pathlib.Path, base_dir: pathlib.Path) -> None:
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(cfg, dict):
            return

        for spec in (cfg.get("sha256_manifests") or []):
            if not isinstance(spec, dict) or not spec.get("path"):
                continue
            mp = self._resolve_entry_path(str(spec["path"]), base_dir)
            if not mp.exists():
                continue
            fmt = str(spec.get("format") or mp.suffix.lstrip(".")).lower()
            sha_cols = spec.get("sha_columns") or ["source_sha256", "sha256", "file_sha256", "cif_sha256"]
            id_col = str(spec.get("id_column") or "id")
            ledger_name = str(spec.get("ledger") or mp.stem)
            iso_label = str(spec.get("isolation") or "EXISTING_WORKSPACE_ASSET")
            cod_col = spec.get("cod_column")

            rows: List[Dict[str, Any]] = []
            try:
                if fmt == "csv":
                    with mp.open("r", encoding="utf-8-sig", errors="replace") as f:
                        rows = list(csv.DictReader(f))
                elif fmt == "json":
                    data = json.loads(mp.read_text(encoding="utf-8"))
                    if isinstance(data, list):
                        rows = [r for r in data if isinstance(r, dict)]
            except Exception:
                continue

            for row in rows:
                rec_id = str(row.get(id_col) or row.get("record_id") or row.get("sample_id") or "")
                info = {
                    "ledger": ledger_name,
                    "id": rec_id,
                    "isolation": iso_label,
                }
                for k in sha_cols:
                    sh = str(row.get(k) or "").strip().lower()
                    if len(sh) == 64 and sh not in self.sha_map:
                        self.sha_map[sh] = info
                if cod_col and row.get(cod_col):
                    cid = str(row.get(cod_col)).strip()
                    if cid:
                        self.cod_map.setdefault(cid, info)
                for m in re.findall(r"(?:COD[_-]?|/cod/)(\d{7})", f"{rec_id} {row.get('source_type', '')}"):
                    self.cod_map.setdefault(m, info)

        for spec in (cfg.get("holdout_receipts") or []):
            if not isinstance(spec, dict) or not spec.get("path"):
                continue
            hp = self._resolve_entry_path(str(spec["path"]), base_dir)
            if not hp.exists():
                continue
            sha_col = str(spec.get("sha_column") or "sha256")
            id_col = str(spec.get("id_column") or "path")
            scope_col = str(spec.get("scope_column") or "scope")
            doi_cols = spec.get("doi_columns") or ["doi", "paper", "source"]
            keywords = tuple(str(k).upper() for k in (spec.get("holdout_keywords") or self.DEFAULT_HOLDOUT_KEYWORDS))
            ledger_name = str(spec.get("ledger") or hp.stem)
            default_isolate = bool(spec.get("default_isolate", False))
            try:
                data = json.loads(hp.read_text(encoding="utf-8"))
                if not isinstance(data, list):
                    continue
            except Exception:
                continue

            for row in data:
                if not isinstance(row, dict):
                    continue
                sh = str(row.get(sha_col) or "").strip().lower()
                scope = str(row.get(scope_col) or "")
                is_holdout = default_isolate or any(kw in scope.upper() for kw in keywords)
                iso = (
                    "ISOLATED_LOCKED_OR_REVEALED_BENCHMARK_NO_TRAIN"
                    if is_holdout
                    else "EXISTING_EXTERNAL_DEV_BENCHMARK"
                )
                info = {
                    "ledger": ledger_name,
                    "id": str(row.get(id_col) or ""),
                    "isolation": iso,
                    "scope": scope[:240],
                }
                if len(sh) == 64:
                    self.sha_map[sh] = info
                for field in doi_cols:
                    val = str(row.get(field) or "")
                    for dm in re.findall(r"10\.\d{4,9}/[^\s;\"']+", val):
                        self._add_doi(dm, info)

    def _load_registry(self, reg_path: pathlib.Path) -> None:
        with reg_path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                    sh = (row.get("sha256") or "").strip().lower()
                    info = {
                        "ledger": "DISCOVERY_ASSET_REGISTRY",
                        "id": row.get("asset_id") or "",
                        "isolation": row.get("isolation_zone") or "CANDIDATE_ASSET",
                    }
                    if len(sh) == 64 and sh not in self.sha_map:
                        self.sha_map[sh] = info
                    for m in re.findall(r"(?:COD[-_]?|/cod/)(\d{7})", f"{row.get('asset_id','')} {row.get('source_url','')}"):
                        self.cod_map.setdefault(m, info)
                except Exception:
                    continue

    def check(self, sha256: Optional[str] = None, cod_id: Optional[str] = None, doi: Optional[str] = None) -> Dict[str, Any]:
        sh_hit = self.sha_map.get((sha256 or "").lower()) if sha256 else None
        cod_hit = self.cod_map.get(str(cod_id).strip()) if cod_id else None
        nd = normalize_doi(doi)
        doi_hits = self.doi_map.get(nd, []) if nd else []
        is_duplicate = bool(sh_hit or cod_hit)
        is_isolated_benchmark = False
        for h in [sh_hit, cod_hit, *doi_hits]:
            if h and "NO_TRAIN" in (h.get("isolation") or ""):
                is_isolated_benchmark = True
        return {
            "is_exact_duplicate": is_duplicate,
            "is_isolated_holdout_or_revealed_benchmark": is_isolated_benchmark,
            "sha256_match": sh_hit,
            "cod_id_match": cod_hit,
            "doi_matches": doi_hits,
        }


def upsert_registry_record(
    registry_jsonl: pathlib.Path,
    record: Dict[str, Any],
    export_csv: Optional[pathlib.Path] = None,
) -> Dict[str, Any]:
    """Upsert a structured Class A/B/C/D asset record into JSONL and optionally synchronize CSV."""
    reg_p = pathlib.Path(registry_jsonl)
    reg_p.parent.mkdir(parents=True, exist_ok=True)
    existing: List[Dict[str, Any]] = []
    if reg_p.exists():
        with reg_p.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.strip():
                    existing.append(json.loads(line))

    norm_rec: Dict[str, Any] = {col: record.get(col, "") for col in ASSET_REGISTRY_COLUMNS}
    if not norm_rec["registered_utc"]:
        norm_rec["registered_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    asset_cls = str(norm_rec["asset_class"]).strip().upper()
    if asset_cls not in ("A", "B", "C", "D"):
        raise ValueError(f"asset_class must be one of A, B, C, D (got {asset_cls!r})")
    norm_rec["asset_class"] = asset_cls

    # Deduplicate by sha256 (when non-empty) or asset_id
    replaced = False
    for idx, row in enumerate(existing):
        same_id = bool(norm_rec["asset_id"] and row.get("asset_id") == norm_rec["asset_id"])
        same_sha = bool(norm_rec["sha256"] and len(str(norm_rec["sha256"])) == 64 and row.get("sha256") == norm_rec["sha256"])
        if same_id or same_sha:
            existing[idx] = norm_rec
            replaced = True
            break
    if not replaced:
        existing.append(norm_rec)

    tmp_jsonl = reg_p.with_name(reg_p.name + ".tmp")
    with tmp_jsonl.open("w", encoding="utf-8") as f:
        for row in existing:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    tmp_jsonl.replace(reg_p)

    if export_csv is not None:
        csv_p = pathlib.Path(export_csv)
        csv_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_csv = csv_p.with_name(csv_p.name + ".tmp")
        with tmp_csv.open("w", encoding="utf-8-sig", newline="") as cf:
            writer = csv.DictWriter(cf, fieldnames=ASSET_REGISTRY_COLUMNS)
            writer.writeheader()
            for row in existing:
                writer.writerow({k: row.get(k, "") for k in ASSET_REGISTRY_COLUMNS})
        tmp_csv.replace(csv_p)

    return {"action": "updated" if replaced else "inserted", "total_records": len(existing), "record": norm_rec}
