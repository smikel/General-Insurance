"""Paper source controls, a real CLI gate and no future information in PPCF."""
import csv
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from general_insurance.reserving import ppcf_taylor as ppcf


class TaylorPPCFTests(unittest.TestCase):
    def test_reject_unpinned_pdf_before_extraction(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            ppcf.load_pinned(b"%PDF-1.6")

    @unittest.skipUnless(os.environ.get("GI_TAYLOR_REAL_PDF"), "requires original Cambridge PDF")
    def test_forecast_unchanged_by_held_out_cash_or_counts(self):
        cells = ppcf.load_pinned(Path(os.environ["GI_TAYLOR_REAL_PDF"]).read_bytes())
        self.assertEqual(len(cells), 63)
        self.assertEqual((cells[1979, 1].closures, cells[1979, 1].paid), (30, 424327))
        self.assertNotIn((1969, 10), cells)
        ref = ppcf.fold(cells, 1978)
        changed = {k: (replace(v, paid=-5_000_000, closures=1_000_000)
                       if v.calendar == 1979 else v) for k, v in reversed(list(cells.items()))}
        del changed[1978, 2]
        alt = ppcf.fold(changed, 1978)
        for key in ("forecasts", "cash_per_closure", "factor_audit"):
            self.assertEqual(ref[key], alt[key], key)
        self.assertNotEqual(ref["metrics"], alt["metrics"])
        self.assertEqual(alt["coverage"][0]["paired_origins"], ref["coverage"][0]["paired_origins"] - 1)
        with self.assertRaisesRegex(ValueError, "after its valuation"):
            ppcf.fit(cells, 1978)

    @unittest.skipUnless(os.environ.get("GI_TAYLOR_REAL_PDF"), "requires original Cambridge PDF")
    def test_cli_results_match_original_cash_and_closure_control_totals(self):
        with tempfile.TemporaryDirectory() as work:
            argv = [sys.executable, "-m", "general_insurance.reserving.ppcf_taylor",
                    "--out", work, "--input", os.environ["GI_TAYLOR_REAL_PDF"]]
            result = subprocess.run(argv, capture_output=True, text=True, check=True)
            self.assertIn("ACT CTP PPCF benchmark:", result.stdout)
            output, = (Path(work) / "act_ctp_ppcf").iterdir()
            manifest = json.loads((output / "run_manifest.json").read_bytes())
            self.assertEqual((manifest["source_paid_aud"], manifest["source_finalisations"]), (26391609, 4989))
            def read(name):
                return list(csv.DictReader(io.StringIO((output / (name+".csv")).read_text(encoding="utf-8-sig"))))
            self.assertEqual([(int(r["cutoff_year"]), int(r["paired_origins"])) for r in read("coverage")],
                             list(zip(ppcf.CUTOFFS, range(3, 8), strict=True)))
            last = [r for r in read("holdout") if r["cutoff_year"] == "1978" and r["matched_for_score"] == "True"]
            self.assertEqual(sum(int(r["actual_paid_aud"]) for r in last), 3929051)
            self.assertEqual(sum(int(r["actual_finalisations"]) for r in last), 394)
            self.assertTrue(all(r["target_calendar_year"] == "1979" for r in last))
            for row in last:
                self.assertAlmostEqual(float(row["ppcf"]), float(row["forecast_incremental_finalisations"]) *
                                       float(row["paid_per_closure_aud"]), places=7)
                self.assertAlmostEqual(float(row["ppcf"]) - float(row["actual_paid_aud"]),
                                       float(row["ppcf_finalisation_count_effect_aud"]) +
                                       float(row["ppcf_cash_per_finalisation_residual_aud"]), places=7)
            latest = {r["model"]: float(r["wape"]) for r in read("metrics")
                      if r["cohort"] == "all_matched" and r["cutoff_year"] == "1978"}
            self.assertAlmostEqual(latest["paid_cl"], .232614244898)
            self.assertAlmostEqual(latest["ppcf"], .496258486252)
            # A rerun verifies, then changing the prior results is detected.
            self.assertEqual(subprocess.run(argv, capture_output=True).returncode, 0)
            (output / "REPORT.md").write_text("edited")
            altered = subprocess.run(argv, capture_output=True, text=True)
            self.assertEqual(altered.returncode, 1)
            self.assertIn("Immutable output mismatch", altered.stderr)
