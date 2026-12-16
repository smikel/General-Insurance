"""Deterministic as-of and official-data tests for fair cash adjustment."""
import csv
from dataclasses import replace
import json
from math import isclose
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from general_insurance.reserving import calendar_detrend as cb, ppci_taylor as nominal


def simple_cash_triangle(last=10):
    # In this transparent control, counts are identical by origin and the
    # calendar cash trend at each age is exactly 10% per year.
    return {(origin, age): nominal.Flow(origin, age, age * 1.1 ** (origin + age - 2), 100 if age == 1 else 0)
            for origin in range(1, last + 1) for age in range(1, last - origin + 2)}


class IndexContract(unittest.TestCase):
    def test_deflates_increments_and_reinflates_prospective_cash(self):
        visible = simple_cash_triangle()
        levels, forward, pairs, audit = cb.build_index(visible, 10)
        self.assertTrue(isclose(forward, 1.1, rel_tol=1e-12))
        self.assertEqual(levels[10], 1.)
        self.assertEqual(len([row for row in audit if row["used_for_prospective_factor"]]), 3)
        self.assertTrue(any(r["status"] == "pair not yet observed" for r in pairs))
        grid = cb.fit(visible, 10)["forecasts"]
        self.assertEqual({r["opening_age"] for r in grid if r["in_scope"]}, set(range(1, 7)))
        for row in (r for r in grid if r["in_scope"]):
            for method in nominal.METHODS:
                self.assertTrue(isclose(row[f"adjusted_{method}"], row[f"before_prospective_{method}"] * forward))
                self.assertTrue(isclose(row[f"adjusted_{method}"] - row[f"nominal_{method}"],
                                        row[f"historical_revaluation_shift_{method}"] + row[f"prospective_shift_{method}"],
                                        abs_tol=1e-12))

    def test_missing_middle_link_or_post_cutoff_input_fails_closed(self):
        visible = simple_cash_triangle()
        with self.assertRaisesRegex(ValueError, "never after"):
            cb.fit(visible, 9)
        for key, row in list(visible.items()):
            if row.calendar == 8 and row.age in (2, 3, 4):
                visible[key] = replace(row, paid=0.)
        with self.assertRaisesRegex(ValueError, "lacks three eligible"):
            cb.fit(visible, 10)


class PublishedTriangles(unittest.TestCase):
    def check_portfolio(self, dataset, env, expected_cells, expected_paid, expected_reports,
                        expected_final_cash, expected_final_wape):
        local = os.environ.get(env)
        if not local:
            self.skipTest(f"Set {env} to the unchanged published source for the real-data test")
        payload = Path(local).read_bytes()
        spec = cb.PORTFOLIOS[dataset]
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            spec.loader(payload[:-1] + bytes([payload[-1] ^ 1]))
        cells = spec.loader(payload)
        self.assertEqual((len(cells), sum(x.paid for x in cells.values()), sum(x.reports for x in cells.values())),
                         (expected_cells, expected_paid, expected_reports))
        cutoff = spec.cutoffs[-1]
        unchanged = cb.fold(cells, cutoff)
        changed = {key: (replace(row, paid=row.paid * 20 + 500, reports=row.reports + 8000)
                         if row.calendar > cutoff else row) for key, row in cells.items()}
        mutated = cb.fold(changed, cutoff)
        for name in ("forecasts", "factors", "paid_per_notification", "calendar_index", "calendar_pairs"):
            self.assertEqual(unchanged[name], mutated[name])
        self.assertNotEqual(unchanged["metrics"], mutated["metrics"])
        benchmark = nominal.fold(cells, cutoff)
        for r in benchmark["metrics"]:
            row = next(a for a in unchanged["metrics"] if
                       (a["cohort"], a["model"]) == (r["cohort"], f"nominal_{r['model']}"))
            self.assertEqual((r["forecast_cash"], r["wape"]), (row["forecast_cash"], row["wape"]))
        with TemporaryDirectory() as path:
            command = [sys.executable, "-m", "general_insurance.reserving.calendar_detrend",
                       "--dataset", dataset, "--input", local, "--out", path]
            for _ in range(2):  # repeat user CLI; immutable result is safe to reuse
                result = subprocess.run(command, check=True, text=True, capture_output=True)
                self.assertIn(f"({dataset})", result.stdout)
            dirs = list(Path(path).glob(f"calendar_detrend_{dataset}/*"))
            self.assertEqual(len(dirs), 1)
            entry = dirs[0]
            manifest = json.loads((entry / "run_manifest.json").read_bytes())
            self.assertEqual(manifest["source_sha256"], spec.source_sha256)
            self.assertEqual(manifest["final_test_cash_period"], spec.last_period)
            self.assertEqual(manifest["external_cpi"], "not used")
            with (entry / "metrics.csv").open(newline="", encoding="utf-8-sig") as stream:
                final = [row for row in csv.DictReader(stream) if row["cohort"] == "all_matched"
                         and row["stage"] == "final_test"]
            self.assertEqual(tuple(r["model"] for r in final), cb.VARIANTS)
            self.assertEqual({int(r["matched_origins"]) for r in final}, {6})
            self.assertEqual({float(r["actual_cash"]) for r in final}, {expected_final_cash})
            for row, expected in zip(final, expected_final_wape):
                self.assertAlmostEqual(float(row["wape"]), expected, places=4)
        return cells

    def test_taylor_real_data_and_cli(self):
        self.check_portfolio("taylor", "GI_TAYLOR_REAL_RDA", 171, 552175., 15113,
                             51891., (.2784, .4177, .2262, .2278))

    def test_dcl_real_data_and_cli(self):
        cells = self.check_portfolio("dcl", "GI_DCL_SOURCE_TAR", 190, 460770890., 94467,
                                     39168188., (.3023, .2784, .1277, .2643))
        # A signed incremental paid adjustment is retained in the source.
        self.assertEqual(sum(row.paid < 0 for row in cells.values()), 1)


if __name__ == "__main__":
    unittest.main()
