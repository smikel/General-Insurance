"""Verify original-source PPCI, actual source capture and valuation freezing."""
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

from general_insurance.reserving import ppci_taylor as ppci


class TaylorPPCITests(unittest.TestCase):
    def test_reject_unpinned_rda(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            ppci.load_pinned(b"not the publisher release")

    @unittest.skipUnless(os.environ.get("GI_TAYLOR_REAL_RDA"), "requires pinned CASdatasets RDA")
    def test_calendar_mask_independent_of_actual_future_counts_or_payments(self):
        src = Path(os.environ["GI_TAYLOR_REAL_RDA"])
        data = ppci.load_pinned(src.read_bytes())
        self.assertEqual(len(data), 171)
        self.assertEqual((data[1994, 2].reports, data[1994, 2].paid), (161, 5497))
        self.assertEqual(data[1994, 2].calendar, 1995)
        self.assertNotIn((1994, 3), data)
        ref = ppci.fold(data, 1994)
        altered = {k: (replace(v, paid=-5_000_000, reports=1_000_000)
                       if v.calendar == 1995 else v) for k, v in reversed(list(data.items()))}
        del altered[1994, 2]
        alt = ppci.fold(altered, 1994)
        for key in ("forecasts", "factors", "paid_per_notification"):
            self.assertEqual(ref[key], alt[key], key)
        self.assertNotEqual(ref["metrics"], alt["metrics"])
        self.assertEqual(alt["coverage"][0]["matched_origins"], 5)
        with self.assertRaisesRegex(ValueError, "after the cutoff"):
            ppci.forecast(data, 1994)

    @unittest.skipUnless(os.environ.get("GI_TAYLOR_REAL_RDA"), "requires pinned CASdatasets RDA")
    def test_actual_cli_final_diagonal_and_immutable_report(self):
        with tempfile.TemporaryDirectory() as work:
            args = [sys.executable, "-m", "general_insurance.reserving.ppci_taylor", "--out", work,
                    "--input", os.environ["GI_TAYLOR_REAL_RDA"]]
            call = subprocess.run(args, text=True, capture_output=True, check=True)
            self.assertIn("Australian motor PPCI benchmark:", call.stdout)
            folder, = (Path(work) / "taylor_motor_ppci").iterdir()
            source = json.loads((folder / "run_manifest.json").read_bytes())
            self.assertEqual((source["source_cells"], source["source_incremental_notified"],
                              source["source_incremental_paid"]), (171, 15113, 552175))
            self.assertEqual(source["final_test_cash_calendar_year"], 1995)
            def read(name):
                return list(csv.DictReader(io.StringIO((folder / (name+".csv")).read_text(encoding="utf-8-sig"))))
            last = [r for r in read("holdout") if r["stage"] == "final_test" and r["matched_for_score"] == "True"]
            self.assertEqual([int(r["origin"]) for r in last], list(range(1989, 1995)))
            self.assertEqual(sum(float(r["actual_next_paid"]) for r in last), 51891)
            self.assertEqual(sum(int(r["actual_next_new_notifications"]) for r in last), 235)
            self.assertTrue(all(r["target_calendar_year"] == "1995" for r in last))
            for r in last:
                n0 = float(r["opening_notifications"])
                forecast_n1 = float(r["forecast_next_cumulative_notifications"])
                actual_n1 = n0 + int(r["actual_next_new_notifications"])
                self.assertEqual(float(r["actual_next_cumulative_notifications"]), actual_n1)
                unit = float(r["implied_cash_per_next_cumulative_notification"])
                self.assertAlmostEqual(float(r["ppci"]), forecast_n1 * unit, places=8)
                self.assertAlmostEqual(float(r["ppci_notification_volume_effect"]), (forecast_n1 - actual_n1) * unit)
                self.assertAlmostEqual(float(r["ppci"]) - float(r["actual_next_paid"]),
                                       float(r["ppci_notification_volume_effect"]) +
                                       float(r["ppci_cash_per_notification_residual"]))
            metrics = {(r["cohort"],r["model"]): r for r in read("metrics") if r["stage"] == "final_test"}
            self.assertAlmostEqual(float(metrics["all_matched","paid_cl"]["wape"]), .278413255967)
            self.assertAlmostEqual(float(metrics["all_matched","ppci"]["wape"]), .417715420629)
            self.assertTrue(all(r["omitted_origin"] == "1992" for (cohort,_),r in metrics.items() if cohort.startswith("omit")))
            subprocess.run(args, capture_output=True, check=True)
            (folder / "REPORT.md").write_text("amended")
            denied = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(denied.returncode, 1)
            self.assertIn("Immutable output mismatch", denied.stderr)
