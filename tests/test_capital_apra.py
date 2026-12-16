"""APRA capital arithmetic and optional real-release command regression."""
import csv
from datetime import date, datetime
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from general_insurance.capital import (
    BASE, BRANCH, BRANCH_BASE, EXCESS, HEADER, NON_BRANCH, PCA, SOURCE_SHA256,
    movement_rows, read_positions, read_release,
)

ROOT = Path(__file__).resolve().parents[1]
ABN = 48005297807


def rows(quarter, *, abn=ABN, branch=NON_BRANCH, base=5_977_434_000, pca=3_511_680_000, excess=2_465_754_000):
    for item, value in ((BASE if branch == NON_BRANCH else BRANCH_BASE, base), (PCA, pca), (EXCESS, excess)):
        yield (datetime.fromisoformat(quarter), "Test insurer", abn, "Insurers in large groups",
               "Direct insurers", branch, None, item, "Capital adequacy", "Stock", value)


class CapitalArithmetic(unittest.TestCase):
    def test_accept_only_observed_release_basis_and_keep_branch_exclusions_separate(self):
        actuals, excluded = read_positions(
            [HEADER, *rows("2026-09-30"), *rows("2026-09-30", abn=12146546661, branch=BRANCH)]
        )
        self.assertEqual(len(actuals), 1)
        self.assertEqual(actuals[0].coverage, "1.702158")
        self.assertEqual(actuals[0].source_cells, ("K2", "K3", "K4"))
        self.assertEqual(actuals[0].residual, 0)
        self.assertEqual(excluded[0][1], "12146546661")
        self.assertEqual(excluded[0][-2], "K5")
        self.assertIn("not capital base", excluded[0][-1])

    def test_rounding_residual_is_visible_not_reallocated(self):
        actuals, _ = read_positions([HEADER, *rows("2026-06-30", excess=2_465_755_000)])
        self.assertEqual(actuals[0].residual, -1_000)
        self.assertEqual(actuals[0].published_excess, 2_465_755_000)

    def test_bad_scope_missing_facts_duplicate_unreconciled_and_zero_pca_fail_closed(self):
        good = list(rows("2026-09-30"))
        for candidate, match in (
            ([HEADER, *rows("2026-09-29")], "Unsupported as-at quarter"),
            ([HEADER, *rows("2026-09-30", pca=0)], "Non-positive PCA"),
            ([HEADER, *rows("2026-09-30", excess=2_465_752_000)], "not reconciled"),
            ([HEADER, *rows("2026-09-30", excess=None)], "Missing or non-AUD-thousand"),
            ([HEADER, *good[:-1]], "Incomplete capital controls"),
            ([HEADER, *good, good[0]], "duplicate capital data"),
            ([HEADER, (*good[0][:5], BRANCH, *good[0][6:]), *good[1:]], "Branch basis mismatch"),
            ([(*HEADER[:-1], "Amount"), *good], "worksheet headers"),
        ):
            with self.subTest(match=match), self.assertRaisesRegex(ValueError, match):
                read_positions(candidate)

    def test_movements_compare_only_consecutive_observed_quarters_of_the_same_abn(self):
        actuals, _ = read_positions([
            HEADER,
            *rows("2025-12-31"),
            *rows("2026-06-30", base=6_415_957_000, pca=3_500_665_000, excess=2_915_293_000),
            *rows("2026-09-30"),
            *rows("2026-09-30", abn=21000006226),
        ])
        change, = movement_rows(actuals)
        self.assertEqual(change[0], date(2026, 9, 30))
        self.assertEqual(change[5:], (
            date(2026, 6, 30), "1.832782", "1.702158",
            -438_523_000, 11_015_000, -449_538_000, -449_539_000, 1_000,
        ))

    def test_unreviewed_workbook_is_rejected_before_parsing(self):
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            read_release(b"Not the reviewed workbook")


def cli(*args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "general_insurance", "capital", *args],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )


class CapitalCLI(unittest.TestCase):
    def test_incomplete_sensitivity_has_no_workbook_access_or_outputs(self):
        with TemporaryDirectory() as workspace:
            out = Path(workspace) / "out"
            result = cli("--workbook", "not-a-file", "--stress-loss-aud", "1", "--out", str(out))
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("A sensitivity requires", result.stderr)
            self.assertFalse(out.exists())

    @unittest.skipUnless(os.environ.get("APRA_GI_CAPITAL_XLSX"), "set APRA_GI_CAPITAL_XLSX to replay the official release")
    def test_original_workbook_cli_reconciles_and_sensitivity_does_not_replace_actuals(self):
        with TemporaryDirectory() as workspace:
            out = Path(workspace) / "out"
            result = cli(
                "--workbook", os.environ["APRA_GI_CAPITAL_XLSX"], "--out", str(out), "--abn", str(ABN),
                "--stress-date", "2026-09-30", "--stress-loss-aud", "250000000",
                "--stress-rationale", "Illustrative fall in eligible capital",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["source_sha256"], SOURCE_SHA256)
            self.assertEqual((manifest["quarter_count"], manifest["insurer_count"]), (13, 1))
            self.assertEqual((manifest["source_non_branch_rows"], manifest["source_branch_exclusions"]), (702, 411))
            with (out / "capital.csv").open(encoding="utf-8", newline="") as f:
                history = list(csv.DictReader(f))
            self.assertEqual(len(history), 13)
            self.assertEqual(history[-1]["capital_base_aud"], "5977434000")
            self.assertEqual(history[-1]["pca_aud"], "3511680000")
            self.assertEqual(history[-1]["reported_excess_aud"], "2465754000")
            self.assertEqual(history[-1]["coverage_x"], "1.702158")
            self.assertEqual(history[-1]["capital_base_cell"], "K18")
            with (out / "sensitivity.csv").open(encoding="utf-8", newline="") as f:
                sensitivity, = csv.DictReader(f)
            self.assertEqual(sensitivity["sensitivity_coverage_x"], "1.630967")
            self.assertEqual(sensitivity["sensitivity_excess_to_pca_aud"], "2215754000")
            self.assertEqual(sensitivity["unchanged_pca_aud"], history[-1]["pca_aud"])


if __name__ == "__main__":
    unittest.main()
