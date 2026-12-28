# Structured Output Protocol — Scientific Discovery Skill v1.0.0

All CLI commands emit UTF-8 JSON with top-level provenance fields `skill_version` (`"1.0.0"`), `command`, and `retrieved_utc` (ISO-8601 UTC).

## 1. `search` Output Schema
```json
{
  "skill_version": "1.0.0",
  "command": "search",
  "retrieved_utc": "2026-12-24T04:20:00Z",
  "query": "PNN-PZT XRD",
  "filters": {
    "title": null,
    "author": null,
    "doi": null,
    "elements": null,
    "exclude_elements": null,
    "strict_elements": null,
    "formula": null,
    "space_group_number": null
  },
  "sources": {
    "openalex": {
      "status": "ok",
      "data": [
        {
          "source": "openalex",
          "record_type": "article",
          "doi": "10.1016/j.xcrp.2025.102602",
          "title": "...",
          "authors": ["..."],
          "year": 2025,
          "venue": "Cell Reports Physical Science",
          "is_oa": true,
          "oa_url": "https://...",
          "licenses": ["cc-by"],
          "abstract": "...",
          "candidate_links": ["https://..."]
        }
      ]
    }
  },
  "deduplicated_count": 12,
  "deduplicated_records": [],
  "cache_stats": {"entries": 18, "total_hits": 4, "total_bytes": 142910}
}
```
When an upstream source fails or is access-restricted, its entry in `sources` never crashes the batch; instead it reports:
- `{"status": "error", "error": "HTTPError: HTTP Error 429: Too Many Requests"}` or
- `{"status": "restricted", "reason": "http_403_access_restricted", "http_status": 403}`.

## 2. `trace` Output Schema
```json
{
  "skill_version": "1.0.0",
  "command": "trace",
  "doi": "10.1016/j.xcrp.2025.102602",
  "recursion_depth": 2,
  "related_dois": [
    {"doi": "10.5281/zenodo.15157510", "relation": "datacite_linked_dataset", "source": "datacite_related"}
  ],
  "candidates": [
    {
      "url": "https://zenodo.org/api/records/15157510/files/...",
      "source": "zenodo",
      "kind": "repository_file_candidate",
      "filename": "...",
      "bytes": 14665545,
      "upstream_checksum": "md5:36cdf5f754d00131d0a8d885d2c4a9f8",
      "related_doi": "10.5281/zenodo.15157510",
      "license_metadata": ["cc-by-4.0"],
      "review_required": true
    }
  ],
  "workspace_check": {
    "is_exact_duplicate": false,
    "is_isolated_holdout_or_revealed_benchmark": false,
    "doi_matches": []
  }
}
```

## 3. `fetch` / `inspect` Output Schema
```json
{
  "skill_version": "1.0.0",
  "command": "fetch",
  "status": "downloaded",
  "url": "https://qiserver.ugr.es/cod/1545192.cif",
  "path": "downloads/COD_1545192_La2Zr2O7.cif",
  "bytes": 3842,
  "sha256": "...",
  "integrity_status": "SHA256_VERIFIED",
  "file_inspection": {
    "detected_type": "cif_crystal_structure",
    "extension": ".cif",
    "is_valid_scientific_file": true
  },
  "cif_physics_audit": {
    "status": "verified_ok",
    "engine": "pymatgen",
    "simulation_grade": "ideal_bragg_sticks_cuka1",
    "formula_full": "La16 Zr16 O56",
    "formula_reduced": "La2Zr2O7",
    "has_disordered_or_partial_occupancy": false,
    "crystal_system": "cubic",
    "space_group_number": 227,
    "space_group_symbol": "Fd-3m",
    "cell": {"a": 10.793, "b": 10.793, "c": 10.793, "alpha": 90.0, "beta": 90.0, "gamma": 90.0, "volume": 1257.26},
    "cuka1_reflection_count_10_80": 26,
    "top_cuka1_ideal_sticks": []
  },
  "workspace_check": {
    "is_exact_duplicate": false,
    "is_isolated_holdout_or_revealed_benchmark": false
  }
}
```

## 4. Class A–D Knowledge Asset Registry Schema (`knowledge_asset_registry.jsonl` / `.csv`)

Every registered asset record contains 31 standardized columns:
1. `asset_id`: Unique stable identifier (e.g., `CIF-COD-1545192`, `EXP-ZENODO-15230748-01`, `LIT-APL-2025-0242877`).
2. `asset_class`: `A` (verified reusable CIF / complete crystal structure), `B` (verified phase-labeled experimental PXRD), `C` (unit-cell / SG / series physical evidence), or `D` (literature / candidate lead).
3. `material_family`: User-defined domain or material family label (e.g., `perovskite`, `pyrochlore`, `oxide`, `secondary_impurity`).
4. `material_composition`: Explicit chemical formula or nominal composition series.
5. `crystal_system`: `cubic`, `tetragonal`, `orthorhombic`, `trigonal`, `monoclinic`, `hexagonal`, `triclinic`, `coexistence_multi`, or `unspecified`.
6. `space_group_symbol`, `space_group_number`: Verified H-M symbol and IT number (`1–230`) where established.
7. `cell_a`, `cell_b`, `cell_c`, `cell_alpha`, `cell_beta`, `cell_gamma`, `cell_volume`: Unit-cell parameters (`Å`, `deg`, `Å³`).
8. `temperature_and_conditions`: Measurement/synthesis temperature, sintering/poling state, powder vs. bulk ceramic.
9. `radiation_wavelength`: Confirmed X-ray/neutron/synchrotron wavelength (e.g., `Cu Ka (1.5406/1.5444 A)`, `Synchrotron 0.413 A`, or `unconfirmed`).
10. `structure_origin_type`: Strictly distinguishes `author_experimental_cif`, `database_experimental_cif`, `dft_computed_structure`, `experimental_pxrd_dataset`, `cell_parameters_only_no_cif`, or `literature_lead_only`.
11. `source_platform`, `doi`, `source_url`, `local_path`, `file_type`, `bytes`, `sha256`, `license`.
12. `label_provenance`: Exact basis for phase/symmetry assignment (e.g., `Rietveld refinement in Table 1`, `Neutron diffraction CIF`, `Author qualitative XRD peak assignment`).
13. `uncertainty_and_caveats`: Partial occupancy disorder, unconfirmed radiation, pseudocubic broadening ambiguity, or NC/ND license restriction.
14. `workspace_relation`: Relation to user-configured manifests or prior registry entries (e.g., `NEW_ASSET`, `COMPLEMENTS_EXISTING`, `EXISTING_NOT_REDOWNLOADED`).
15. `isolation_zone`: `CANDIDATE_DATA_SCALING_TRAIN_ELIGIBLE`, `CANDIDATE_DEV_OR_PHYSICS_REFERENCE_ONLY`, `CANDIDATE_FUTURE_INDEPENDENT_EVAL_POOL`, or `ISOLATED_LOCKED_OR_REVEALED_BENCHMARK_NO_TRAIN`.
16. `recommended_use` and `registered_utc`.
