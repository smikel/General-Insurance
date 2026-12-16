"""Matched reporting-age checks and an optional real APRA CLI replay."""
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from general_insurance.commercial.ncpd_liability import Cohort
from general_insurance.commercial.ncpd_maturity import ClaimYear, inspect_cell, summarise

ROOT = Path(__file__).resolve().parents[1]


def facts(incurred, paid):
    period = ClaimYear()
    period.add(incurred, paid)
    return period


def group(year=2020):
    return Cohort(year, "PUB", "(c) 10m or more", "Published occupation", 100, 2200, 300, None)


class LiabilityMaturity(unittest.TestCase):
    def test_fixed_exposure_and_signed_case_bridge(self):
        periods = {2020: facts(0, 0), 2022: facts(100, 30), 2023: facts(200, 70), 2024: facts(50, 60)}
        result = inspect_cell(group(), periods, 4, 5)
        self.assertEqual(result["baseline_visible_years"], "2020;2022;2023")
        self.assertEqual(result["frozen_age4_weighted_risk"], 100)
        self.assertEqual(result["status"], "paired_published")
        self.assertEqual((result["earlier_cumulative_incurred_aud"], result["later_cumulative_incurred_aud"]), (300, 350))
        self.assertEqual((result["reported_incurred_movement_aud"], result["reported_paid_movement_aud"],
                          result["implied_case_movement_aud"]), (50, 60, -10))
        summary = summarise([result])
        self.assertAlmostEqual(summary["reported_incurred_change_pct"], 100 / 6)
        self.assertEqual(summary["reported_incurred_change_per_fixed_weighted_risk_aud"], 0.5)

    def test_missing_endpoint_or_suppressed_incurred_is_not_zero(self):
        start = {2021: facts(0, 0), 2022: facts(100, 10), 2023: facts(200, 70)}
        for extra, state in (({}, "no_named_later_endpoint"),
                             ({2024: facts("*", 4)}, "published_incurred_unavailable")):
            with self.subTest(state=state):
                row = inspect_cell(group(), {**start, **extra}, 4, 5)
                self.assertEqual(row["status"], state)
                self.assertIsNone(row["reported_incurred_movement_aud"])
                self.assertIsNone(summarise([row])["reported_incurred_change_pct"])
        after_release = inspect_cell(group(2021), {2024: facts(300, 200)}, 4, 5)
        self.assertEqual(after_release["status"], "after_release")
        self.assertIsNone(after_release["later_cumulative_incurred_aud"])

    def test_unknown_paid_keeps_signed_movement_unsplit(self):
        early = {2022: facts(100, 10), 2023: facts(200, 70)}
        current = facts(-25, "*")
        row = inspect_cell(group(), {**early, 2024: current}, 4, 5)
        self.assertEqual(row["status"], "paired_published")
        self.assertIsNone(row["reported_paid_movement_aud"])
        self.assertIsNone(row["implied_case_movement_aud"])
        self.assertEqual(row["unsplit_movement_aud"], -25)
        self.assertEqual(summarise([row])["reported_incurred_movement_aud"], -25)
        with self.assertRaisesRegex(ValueError, "does not reconcile"):
            inspect_cell(group(), {2023: facts(301, 10)}, 4, 5)

    @unittest.skipUnless(os.environ.get("GI_NCPD_POLICY_ZIP") and os.environ.get("GI_NCPD_CLAIMS_ZIP"),
                         "set GI_NCPD_POLICY_ZIP and GI_NCPD_CLAIMS_ZIP to the official APRA archives")
    def test_original_apra_cli_maturity_receipt(self):
        with TemporaryDirectory() as d:
            out = Path(d) / "run"
            result = subprocess.run(
                [sys.executable, "-B", "-m", "general_insurance.commercial.ncpd_maturity",
                 "--policy", os.environ["GI_NCPD_POLICY_ZIP"], "--claims", os.environ["GI_NCPD_CLAIMS_ZIP"],
                 "--out", str(out)], cwd=ROOT, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            groups = json.loads((out / "maturity.json").read_text(encoding="utf-8"))["transitions"]
            cases = (
                ("2020", "age3_to_4", 43, 36, 119700047, 98858009, 118162013, 10765013, 8538991),
                ("2020", "age4_to_5", 43, 22, 119700047, 115117534, 125739089, 13056658, -2435103),
                ("2021", "age3_to_4", 46, 33, 154348621, 119910720, 150424260, 18172444, 12341096),
            )
            fields = ("benchmark_cells", "paired_cells", "benchmark_age4_incurred_aud",
                      "earlier_cumulative_incurred_aud", "later_cumulative_incurred_aud",
                      "reported_paid_movement_aud", "implied_case_movement_aud")
            for year, transition, *expected in cases:
                self.assertEqual([groups[year][transition][k] for k in fields], expected)
            result = groups["2021"]["age4_to_5"]
            self.assertEqual(result["statuses"], {"after_release": 46})
            self.assertIsNone(result["reported_incurred_movement_aud"])
            self.assertIn("A$10.622m", (out / "summary.md").read_text(encoding="utf-8"))
            with (out / "maturity-cells.csv").open(encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 178)
            for row in rows:
                if row["status"] != "paired_published":
                    self.assertEqual(row["later_cumulative_incurred_aud"], "")


if __name__ == "__main__":
    unittest.main()
