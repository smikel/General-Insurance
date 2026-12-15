"""PPCI/PPCF public disclosure, no leakage and actual ZIP acceptance."""
import csv
import dataclasses
import json
import os
from pathlib import Path
import tempfile
import unittest

from general_insurance.ncpd_count_reserving.__main__ import main
from general_insurance.ncpd_count_reserving.model import CUTOFFS, fold, metrics
from general_insurance.ncpd_count_reserving.source import SCOPE, Flow, aggregate_rows


def row(period, origin, reports, closures, paid, *, kind="PUB", report_event=None, final_event=None):
    tags = list(SCOPE.values())
    tags[0] = kind
    return (period, origin, origin, report_event or period, final_event or period, *tags,
            reports, closures, paid, 1000)


class NCPDCountTests(unittest.TestCase):
    def test_masked_scope_never_assigned_and_misaligned_year_never_reallocated(self):
        flows, audit, detail = aggregate_rows([
            row(2018, 2018, 4, 0, -10),
            row(2019, 2018, 2, 2, 50, report_event=2018, final_event="*"),
            row(2019, 2018, 12, 10, 3000, kind="*"),
        ], {(2018, 1), (2018, 2)})
        first, second = flows[2018, 1], flows[2018, 2]
        self.assertEqual((first.paid, first.finalisations), (-10, 0))
        self.assertEqual((second.period, second.new_reports, second.finalisations, second.paid), (2019, 2, 2, 50))
        self.assertEqual(audit["compatible_unresolved_rows"], 1)
        self.assertEqual(audit["reported_earlier_event_year_count"], 2)
        self.assertEqual(detail[-1]["finalised_non_numeric_event_year_count"], 2)
        self.assertEqual(audit["signed_negative_cash_cells"], 1)
        self.assertEqual(audit["nonzero_cash_zero_finalisations_cells"], 1)

    def test_missing_suppressed_or_negative_counts_block_not_impute(self):
        for val in ("<5", "*", None, -1):
            with self.subTest(val=val), self.assertRaisesRegex(ValueError, "unavailable"):
                aggregate_rows([row(2018, 2018, val, 2, 10)], {(2018, 1)})
        with self.assertRaisesRegex(ValueError, "no imputation"):
            aggregate_rows([], {(2018, 1)})

    def test_future_sentinel_cannot_change_count_fit_or_closure_anchoring(self):
        d = {}
        for origin in range(2010, 2025):
            for age in range(1, min(2025 - origin, 7) + 1):
                d[origin, age] = Flow(origin, origin + age - 1, 100 / age,
                                      100 // age, (80 + origin % 4) // age)
        cutoff = 2020
        altered = {k: dataclasses.replace(v, paid=-90000, new_reports=900000, finalisations=1000000)
                   if v.period > cutoff else v for k, v in reversed(list(d.items()))}
        del altered[2020, 2]
        ref = fold(d, cutoff)
        alt = fold(altered, cutoff)
        self.assertTrue(ref["forecast"])
        for key in ("forecast", "factor_audit", "rate_audit", "closure_maturity", "exclusions"):
            self.assertEqual(ref[key], alt[key], key)
        self.assertNotEqual(ref["holdout"], alt["holdout"])
        self.assertTrue(alt["target_missing"])
        forecasts = {r["model"]: r for r in ref["forecast"] if r["origin"] == 2020}
        self.assertNotEqual(forecasts["ppci"]["next_year_cash"], forecasts["ppcf_period_proxy"]["next_year_cash"])

    def test_common_scoring_rejects_mismatched_actuals_and_omits_same_origin(self):
        rows = [{"origin": o, "target": "next", "model": m, "actual": actual, "error": actual * pct}
                for o, actual in ((2018, 10), (2019, -90))
                for m, pct in (("paid_cl", .2), ("ppci", .1), ("ppcf_period_proxy", .25))]
        out = [r for r in metrics(rows, omit_largest=True) if r["comparison"] == "all_three_common"]
        self.assertEqual(len(out), 3)
        self.assertTrue(all(r["omitted_largest_actual_origin"] == 2019 and r["matched_origins"] == 1 for r in out))
        with self.assertRaisesRegex(ValueError, "disagree"):
            list(metrics(rows[:-1] + [dict(rows[-1], actual=-91)]))

    @unittest.skipUnless(os.environ.get("GI_NCPD_REAL_ZIP"), "requires pinned APRA ZIP")
    def test_real_workbook_through_entry_point(self):
        source = os.environ["GI_NCPD_REAL_ZIP"]
        with tempfile.TemporaryDirectory() as temp:
            argv = ["--input", source, "--out", temp]
            self.assertEqual(main(argv), 0)
            root, = (Path(temp) / "ncpd_count_reserving").iterdir()
            audit = json.loads((root / "source_summary.json").read_text())
            self.assertEqual((audit["selected_source_rows"], audit["triangle_cells"], audit["compatible_unresolved_rows"]),
                             (1407, 105, 190))
            self.assertEqual((audit["total_new_reports"], audit["total_finalisations"], audit["total_paid"]),
                             (31365, 28287, 575919866))
            self.assertEqual((audit["signed_negative_cash_cells"], audit["nonzero_cash_zero_finalisations_cells"]), (2, 9))
            with (root / "metrics.csv").open(encoding="utf-8-sig", newline="") as f:
                scored = [r for r in csv.DictReader(f) if r["comparison"] == "all_three_common"]
            self.assertEqual({int(r["cutoff_year"]) for r in scored}, set(CUTOFFS))
            self.assertTrue(all(int(r["matched_origins"]) == 6 for r in scored if r["target"] == "next_year_cash"))
            observed = {(r["cutoff_year"], r["model"]): float(r["wape"]) for r in scored if r["target"] == "next_year_cash"}
            self.assertLess(observed["2019", "ppci"], observed["2019", "paid_cl"])
            self.assertGreater(observed["2023", "ppci"], observed["2023", "paid_cl"])
            self.assertTrue((root / "metrics_without_largest_actual_origin.csv").exists())
