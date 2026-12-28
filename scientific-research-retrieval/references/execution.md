# Execution Reference — Scientific Discovery Skill v1.0.0

## 1. Environment & Interpreter Selection

All core modules (HTTP client, SQLite cache, 15 adapters, bidirectional trace engine, resumable downloader, magic-byte inspection, deduplication index, and JSONL/CSV registry) use the **Python 3.9+ standard library** with zero mandatory third-party packages. Verified live on **Python 3.11**.

`pymatgen` is strictly **optional**: if installed in your Python environment, `--verify-cif` runs automated symmetry, occupancy, and ideal Cu Kα1 Bragg stick checks; without it, `discover.py` falls back gracefully to regex CIF header parsing (`status: "header_parsed_no_pymatgen"`).

```bash
python scripts/discover.py preflight
```

### Optional Environment Variables (Never hardcode secrets in scripts)
- `DISCOVERY_EMAIL`: Optional polite-pool contact email for Crossref, OpenAlex, and Unpaywall. (Unpaywall requires an email query parameter to resolve OA records; leave unset if not using Unpaywall or pass your own contact email.)
- `OPENALEX_API_KEY`: Optional OpenAlex API key for dedicated daily quota. (Redacted before SQLite caching and logging.)
- `S2_API_KEY` (or `SEMANTIC_SCHOLAR_API_KEY`): Optional Semantic Scholar API key sent via `x-api-key` header.
- `MP_API_KEY`: Optional Materials Project API key (detected by `preflight` if present in environment).
- `SCIENTIFIC_DISCOVERY_CACHE_DIR`: Override default SQLite cache directory (cross-platform default: `%LOCALAPPDATA%\scientific-discovery\cache` on Windows, `$XDG_CACHE_HOME/scientific-discovery` or `~/.cache/scientific-discovery` on Linux/macOS).
- `SCIENTIFIC_DISCOVERY_WORKSPACE_ROOT`: Optional user directory containing a `discovery_index.json` deduplication/holdout config.
- `SCIENTIFIC_DISCOVERY_INDEX_CONFIG`: Optional explicit path to a `discovery_index.json` file.

---

## 2. Generic Deduplication & Holdout Isolation (`discovery_index.json`)

To cross-check downloads and traced DOIs against existing local manifests or locked evaluation benchmarks without coupling the skill to any specific project, supply `--index-config path/to/discovery_index.json` (or place `discovery_index.json` inside `--workspace-root`):

```json
{
  "sha256_manifests": [
    {
      "path": "manifests/existing_dataset.csv",
      "format": "csv",
      "sha_columns": ["source_sha256", "sha256", "cif_sha256"],
      "id_column": "sample_id",
      "cod_column": "cod_id",
      "ledger": "EXISTING_DATASET",
      "isolation": "EXISTING_WORKSPACE_ASSET"
    }
  ],
  "holdout_receipts": [
    {
      "path": "benchmarks/holdout_receipts.json",
      "sha_column": "sha256",
      "id_column": "path",
      "scope_column": "scope",
      "doi_columns": ["doi", "paper", "source"],
      "ledger": "HOLDOUT_RECEIPTS",
      "default_isolate": false
    }
  ]
}
```
Relative paths inside `discovery_index.json` resolve against the config file's parent directory. Any entry matching holdout keywords (`RESERVED FINAL`, `DO NOT OPEN OR TRAIN`, `REVEALED`, `NEVER TUNE`, `NOT FOR FURTHER TUNING`, `HOLDOUT`, `TEST_ONLY`, `NO_TRAIN`) or `default_isolate: true` is automatically tagged `ISOLATED_LOCKED_OR_REVEALED_BENCHMARK_NO_TRAIN`.

---

## 3. CLI Commands & Query Examples

### 3.1 Preflight Check
```bash
python scripts/discover.py preflight --out preflight.json --overwrite
```
Verifies Python version, optional `pymatgen` availability, SQLite WAL cache statistics, boolean flags for optional environment variables (never printing secret values), and counts of indexed SHA-256 hashes, COD IDs, and benchmark DOIs.

### 3.2 Academic Literature & Open Repository Search (`search`)
Supported `--sources`:
- **Literature**: `crossref`, `openalex`, `semanticscholar`, `europepmc`, `unpaywall` (requires `--doi`), `arxiv`
- **Data & Structures**: `zenodo`, `datacite`, `figshare`, `dryad`, `materials_cloud`, `mendeley_data`, `dataverse` (`agh.rodbuk.pl` + `dataverse.no`), `cod`, `mp_optimade`

```bash
# 1. Keyword search across literature + open data repositories
python scripts/discover.py search "perovskite ferroelectric XRD" \
  --sources crossref,openalex,europepmc,zenodo,datacite,figshare,mendeley_data \
  --limit 10 --out search_results.json --overwrite

# 2. Author + Title targeted search
python scripts/discover.py search "piezoelectric" --author "Smith" --title "relaxor" \
  --sources crossref,openalex --limit 10 --out search_author.json --overwrite

# 3. Crystallography Open Database (COD) search by elements & space group (3-mirror failover)
python scripts/discover.py search --sources cod --elements "La,Zr,O" --strict-elements 3 --sg 227 \
  --limit 15 --out cod_la2zr2o7.json --overwrite

# 4. COD search excluding organic C/H/N
python scripts/discover.py search --sources cod --elements "Ba,Ti,O" --exclude-elements "C,H,N" \
  --limit 15 --out cod_bto.json --overwrite

# 5. Materials Project OPTIMADE search by element set
python scripts/discover.py search --sources mp_optimade --elements "K,Na,Nb,O" --strict-elements 4 \
  --limit 10 --out mp_knn.json --overwrite
```

### 3.3 Bidirectional DOI & Supplement/Dataset Tracing (`trace`)
Traces **Paper -> Dataset/Supplement/CIF** and **Dataset -> Parent Paper/Version**:
```bash
# Depth-1 trace of a paper DOI
python scripts/discover.py trace "10.1016/j.xcrp.2025.102602" --depth 1 --out trace_d1.json --overwrite

# Depth-2 recursive trace (expands discovered Zenodo/DataCite dataset DOIs)
python scripts/discover.py trace "10.1016/j.xcrp.2025.102602" --depth 2 --out trace_d2.json --overwrite

# Reverse trace from a Zenodo dataset DOI back to its parent article
python scripts/discover.py trace "10.5281/zenodo.15230748" --depth 1 --out trace_zenodo.json --overwrite
```

### 3.4 Legal Download, Resume, Integrity & Optional CIF Physics Audit (`fetch`)
```bash
# Download a COD CIF with multi-mirror fallback, SHA-256 verification, and optional pymatgen check
python scripts/discover.py fetch "https://qiserver.ugr.es/cod/1545192.cif" \
  --dest "downloads/COD_1545192.cif" --verify-cif --out fetch_cif.json --overwrite

# Download an open repository file with provenance DOI check
python scripts/discover.py fetch "https://zenodo.org/api/records/15230748/files/example.zip/content" \
  --dest "downloads/" --doi "10.5281/zenodo.15230748" --out fetch_data.json --overwrite
```
Automatic protections during `fetch`:
- **Duplicate Guard**: Skips redundant download (`skipped_existing_workspace_duplicate`) if the COD ID or expected SHA-256 already exists in `--index-config` or `--registry` (unless `--force-duplicate` is passed).
- **Local File Cache & HTTP Range Resume**: Existing complete files return `cached_existing_file`; interrupted `.part` files resume with `Range: bytes=<offset>-`.
- **HTML Landing-Page Trap Rejection**: If a scientific file URL returns an HTML login/paywall page, `fetch` deletes the `.part` file and reports `rejected_html_landing_or_paywall`.

### 3.5 Forensic File Inspection (`inspect`) & Asset Registration (`register`)
```bash
python scripts/discover.py inspect "downloads/pattern.xy" --out inspect.json --overwrite

python scripts/discover.py register \
  --json record.json \
  --registry "ledgers/knowledge_asset_registry.jsonl" \
  --csv "ledgers/knowledge_asset_registry.csv" \
  --out reg_receipt.json --overwrite
```

### 3.6 Backwards-Compatible v0.3 Positional CLI
```bash
python scripts/discover.py "KNN XRD" --out search.json --overwrite
python scripts/discover.py "10.1016/j.xcrp.2025.102602" --trace --out trace.json --overwrite
```

---

## 4. Testing & Fault Recovery

```bash
python -m unittest discover -s tests -v
```

1. **HTTP 429 Too Many Requests (`semanticscholar`, `arxiv`, `openalex`)**:
   - `core_http.py` honors `Retry-After` and applies exponential backoff plus per-host cooldown windows.
   - If anonymous `semanticscholar` quota is exhausted, omit it from broad keyword sweeps (use `openalex,crossref,europepmc`) and reserve it for targeted DOI lookups.
2. **COD TLS Drop (`www.crystallography.net` EOF errors)**:
   - Automatic failover across `https://qiserver.ugr.es/cod`, `https://www.crystallography.net/cod` (`OP_LEGACY_SERVER_CONNECT`), and `http://cod.ibt.lt/cod`.
3. **DataCite Broad Query Timeout**:
   - Plain-keyword queries are scoped to `titles.title:(...)`; for exact links use `trace` (`relatedIdentifiers.relatedIdentifier:"<doi>"`).
4. **Interrupted Downloads & Sessions**:
   - Partial downloads remain in `<filename>.part` for automatic resume.
   - API responses persist in `http_cache.sqlite` (WAL mode, 7-day default TTL) with sensitive URL query parameters (`api_key`, `token`, etc.) redacted before storage.
