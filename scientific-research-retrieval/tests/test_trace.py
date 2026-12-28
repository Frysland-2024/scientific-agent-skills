import hashlib
import json
import pathlib
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))

import adapters
import asset_audit
import core_http
import discover
import trace_engine


class TestLegacyV03Compatibility(unittest.TestCase):
    """Preserves 100% of the v0.3 unit test contract."""

    def test_doi(self):
        self.assertEqual(discover.doi("https://doi.org/10.1234/ABC"), "10.1234/abc")
        self.assertEqual(discover.doi("DOI: 10.1038/S41467-025-58269-5"), "10.1038/s41467-025-58269-5")

    def test_invalid(self):
        with self.assertRaises(ValueError):
            discover.trace("bad")

    def test_trace_v03_mock(self):
        data = {
            "crossref": {
                "status": "ok",
                "data": {"relation": {"is-supplemented-by": [{"id-type": "doi", "id": "10.1234/data"}]}},
            },
            "zenodo_related": {
                "status": "ok",
                "data": [{"files": [{"links": {"self": "https://zenodo.org/file"}}]}],
            },
            "unpaywall": {"status": "error"},
        }
        with patch.object(discover, "parallel", return_value=data):
            x = discover.trace("10.1234/paper")
            self.assertEqual(len(x["candidates"]), 2)
            self.assertTrue(all(c["review_required"] for c in x["candidates"]))

    def test_error(self):
        self.assertEqual(discover.safe(lambda: 1 / 0)["status"], "error")


class TestCoreCacheAndSecurity(unittest.TestCase):
    def test_sqlite_disk_cache_roundtrip_and_hit_counter(self):
        with tempfile.TemporaryDirectory() as td:
            cache = core_http.DiskCache(pathlib.Path(td) / "cache", default_ttl=3600)
            key = cache.make_key("GET", "https://example.org/api?q=pzt")
            self.assertIsNone(cache.get(key))
            cache.put(key, "GET", "https://example.org/api?q=pzt", 200, "application/json", b'{"ok":true}')
            hit = cache.get(key)
            self.assertIsNotNone(hit)
            self.assertEqual(hit[0], 200)
            self.assertEqual(hit[2], b'{"ok":true}')
            stats = cache.stats()
            self.assertEqual(stats["entries"], 1)
            self.assertEqual(stats["total_hits"], 1)

    def test_challenge_and_access_control_detection(self):
        self.assertEqual(
            core_http._detect_challenge_or_paywall(403, "text/html", b"<html>Forbidden</html>"),
            "http_403_access_restricted",
        )
        self.assertEqual(
            core_http._detect_challenge_or_paywall(200, "text/html", b"<html>Just a moment... cf-turnstile</html>"),
            "anti_bot_or_captcha_challenge",
        )
        self.assertIsNone(
            core_http._detect_challenge_or_paywall(200, "chemical/x-cif", b"data_1545192\n_cell_length_a 10.80\n")
        )

    def test_openalex_abstract_reconstruction(self):
        inv = {"Morphotropic": [0], "phase": [1, 4], "boundary": [2], "in": [3], "PNN-PZT": [5]}
        self.assertEqual(
            adapters.reconstruct_openalex_abstract(inv),
            "Morphotropic phase boundary in phase PNN-PZT",
        )


class TestFileInspectionAndRegistry(unittest.TestCase):
    def test_detect_cif_pxrd_html_and_zip(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)

            # 1. Fake CIF that is actually an HTML login page -> must flag html_landing_or_paywall!
            fake_cif = root / "trap.cif"
            fake_cif.write_text("<!DOCTYPE html><html><head></head><body>Sign in</body></html>", encoding="utf-8")
            ft_fake = asset_audit.detect_file_type(fake_cif)
            self.assertEqual(ft_fake["detected_type"], "html_landing_or_paywall")
            self.assertFalse(ft_fake["is_valid_scientific_file"])

            # 2. Real minimal cubic CIF
            real_cif = root / "SrTiO3.cif"
            real_cif.write_text(
                "data_SrTiO3\n"
                "_symmetry_space_group_name_H-M 'P m -3 m'\n"
                "_symmetry_Int_Tables_number 221\n"
                "_cell_length_a 3.905\n"
                "_cell_length_b 3.905\n"
                "_cell_length_c 3.905\n"
                "_cell_angle_alpha 90\n"
                "_cell_angle_beta 90\n"
                "_cell_angle_gamma 90\n"
                "loop_\n"
                "_atom_site_label\n"
                "_atom_site_type_symbol\n"
                "_atom_site_fract_x\n"
                "_atom_site_fract_y\n"
                "_atom_site_fract_z\n"
                "_atom_site_occupancy\n"
                "Sr1 Sr 0.0 0.0 0.0 1.0\n"
                "Ti1 Ti 0.5 0.5 0.5 1.0\n"
                "O1 O 0.5 0.5 0.0 1.0\n",
                encoding="utf-8",
            )
            ft_cif = asset_audit.detect_file_type(real_cif)
            self.assertEqual(ft_cif["detected_type"], "cif_crystal_structure")
            phys = asset_audit.verify_cif_physics(real_cif)
            self.assertIn(phys["status"], ("verified_ok", "header_parsed_no_pymatgen"))
            if phys["status"] == "verified_ok":
                self.assertEqual(phys["crystal_system"], "cubic")
                self.assertEqual(phys["space_group_number"], 221)

            # 3. 2-column numeric PXRD pattern
            xy = root / "scan.xy"
            lines = [f"{20.0 + 0.02 * i:.4f} {100.0 + (i % 7) * 5.0:.2f}" for i in range(60)]
            xy.write_text("# Cu Ka1\n" + "\n".join(lines) + "\n", encoding="utf-8")
            ft_xy = asset_audit.detect_file_type(xy)
            self.assertEqual(ft_xy["detected_type"], "pxrd_numeric_pattern")
            self.assertEqual(ft_xy["pxrd_profile_summary"]["n_points_sampled"], 60)

            # 4. ZIP archive inspection
            zp = root / "bundle.zip"
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("a.cif", real_cif.read_text(encoding="utf-8"))
                zf.writestr("b.xy", xy.read_text(encoding="utf-8"))
            ft_zip = asset_audit.detect_file_type(zp)
            self.assertEqual(ft_zip["detected_type"], "archive_zip")
            self.assertTrue(ft_zip["zip_crc_ok"])
            self.assertEqual(ft_zip["member_extensions"][".cif"], 1)

    def test_url_secret_redaction_in_cache(self):
        raw = "https://api.openalex.org/works?search=pzt&api_key=SECRET123&mailto=user@example.org"
        redacted = core_http.redact_url_secrets(raw)
        self.assertNotIn("SECRET123", redacted)
        self.assertIn("api_key=REDACTED", redacted)
        self.assertIn("search=pzt", redacted)

        with tempfile.TemporaryDirectory() as td:
            cache = core_http.DiskCache(pathlib.Path(td) / "cache", default_ttl=3600)
            key = cache.make_key("GET", redacted)
            cache.put(key, "GET", redacted, 200, "application/json", b'{"ok":true}')
            # Ensure the SQLite file never contains the raw secret
            db_bytes = (pathlib.Path(td) / "cache" / "http_cache.sqlite").read_bytes()
            self.assertNotIn(b"SECRET123", db_bytes)

    def test_registry_upsert_and_dedup_and_holdout_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            # Configure generic discovery_index.json with a holdout receipt & manifest
            bm_dir = root / "benchmarks"
            bm_dir.mkdir(parents=True)
            holdout_sha = "b" * 64
            (bm_dir / "holdout_receipts.json").write_text(
                json.dumps(
                    [
                        {
                            "path": "holdout_candidate_test.xlsx",
                            "sha256": holdout_sha,
                            "doi": "10.1038/s41467-025-67573-z",
                            "scope": "RESERVED FINAL HOLDOUT — DO NOT OPEN OR TRAIN",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            (root / "discovery_index.json").write_text(
                json.dumps(
                    {
                        "holdout_receipts": [
                            {
                                "path": "benchmarks/holdout_receipts.json",
                                "ledger": "HOLDOUT_RECEIPTS",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            ws_idx = asset_audit.WorkspaceIndex(root)
            chk = ws_idx.check(sha256=holdout_sha)
            self.assertTrue(chk["is_exact_duplicate"])
            self.assertTrue(chk["is_isolated_holdout_or_revealed_benchmark"])

            reg_jsonl = root / "ledgers/registry.jsonl"
            reg_csv = root / "ledgers/registry.csv"
            rec = {
                "asset_id": "CIF-TEST-001",
                "asset_class": "A",
                "material_family": "PLZT",
                "material_composition": "La2Zr2O7",
                "crystal_system": "cubic",
                "space_group_symbol": "Fd-3m",
                "space_group_number": 227,
                "sha256": "a" * 64,
                "license": "CC0-1.0",
                "isolation_zone": "CANDIDATE_DATA_SCALING_TRAIN_ELIGIBLE",
            }
            r1 = asset_audit.upsert_registry_record(reg_jsonl, rec, export_csv=reg_csv)
            self.assertEqual(r1["action"], "inserted")
            self.assertEqual(r1["total_records"], 1)
            # Second upsert with same SHA updates in-place (zero duplication!)
            rec["recommended_use"] = "Pyrochlore impurity simulation"
            r2 = asset_audit.upsert_registry_record(reg_jsonl, rec, export_csv=reg_csv)
            self.assertEqual(r2["action"], "updated")
            self.assertEqual(r2["total_records"], 1)
            self.assertTrue(reg_csv.exists())


class TestBidirectionalTraceMock(unittest.TestCase):
    def test_dataset_to_paper_reverse_trace(self):
        # Verify the v0.3 bug fix: datacite_record relatedIdentifiers now populate candidates & related_dois
        with patch.object(
            trace_engine,
            "run_parallel",
            return_value={
                "crossref": {"status": "error", "error": "404"},
                "openalex": {"status": "ok", "data": []},
                "semanticscholar": {"status": "ok", "data": []},
                "unpaywall": {"status": "error", "error": "404"},
                "europepmc": {"status": "ok", "data": []},
                "datacite_record": {
                    "status": "ok",
                    "data": [
                        {
                            "doi": "10.5281/zenodo.15157510",
                            "licenses": ["cc-by-4.0"],
                            "candidate_links": ["https://zenodo.org/records/15157510"],
                            "related_identifiers": [
                                {
                                    "relationType": "IsSupplementTo",
                                    "relatedIdentifier": "10.1016/j.xcrp.2025.102602",
                                    "relatedIdentifierType": "DOI",
                                }
                            ],
                        }
                    ],
                },
                "datacite_related": {"status": "ok", "data": []},
                "zenodo_related": {"status": "ok", "data": []},
                "zenodo_direct": {
                    "status": "ok",
                    "data": [
                        {
                            "doi": "10.5281/zenodo.15157510",
                            "licenses": ["cc-by-4.0"],
                            "files": [
                                {
                                    "filename": "PNN_PZT_XRD.zip",
                                    "bytes": 14665545,
                                    "checksum": "md5:1234",
                                    "download_url": "https://zenodo.org/api/records/15157510/files/PNN_PZT_XRD.zip/content",
                                }
                            ],
                        }
                    ],
                },
            },
        ), patch.object(trace_engine, "search_cod", return_value=[]):
            res = trace_engine.trace_single_doi("10.5281/zenodo.15157510", use_cache=False)
            rel_dois = [r["doi"] for r in res["related_dois"]]
            self.assertIn("10.1016/j.xcrp.2025.102602", rel_dois)
            urls = [c["url"] for c in res["candidates"]]
            self.assertIn("https://zenodo.org/api/records/15157510/files/PNN_PZT_XRD.zip/content", urls)


if __name__ == "__main__":
    unittest.main()
