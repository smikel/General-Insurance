"""Case proxy, stock-flow identity and signed PCE backtest checks."""
import dataclasses
import math
import unittest

from general_insurance.reserving.core import Cell
from general_insurance.reserving.pce import case_audit, case_proxy, pce_factors, project_case
from general_insurance.reserving.rolling import rolling_fold

from test_reserving_rolling import fixture


class PCETests(unittest.TestCase):
    def test_case_is_not_all_unpaid(self):
        self.assertEqual(case_proxy(Cell(2000, 2, 2001, 40, 160, 990, 45)), 75)
        self.assertEqual(case_proxy(Cell(2000, 2, 2001, 40, 160, 990, 130)), -10)
        self.assertIsNone(case_proxy(Cell(2000, 2, 2001, 40, 160, 990)))

    def test_pay_case_stock_flow_and_signed_increment(self):
        def grid(second_paid, closing_case, bulk=10):
            return {(2000, 1): Cell(2000, 1, 2000, 60, 170, 100, 10),
                    (2000, 2): Cell(2000, 2, 2001, second_paid, second_paid + closing_case + bulk, 100, bulk)}
        data = {"a": grid(990, 800), "b": grid(100, 80), "c": grid(50, 50), "e": grid(20, -1)}
        factors, audit = pce_factors(data, 2)
        row = next(x for x in audit if x["entity"] == "a")
        self.assertEqual(row["peer_groups"], 2)
        self.assertEqual(row["signed_negative_paid_pairs_included"], 1)
        self.assertEqual(row["excluded_negative_closing_case"], 1)
        self.assertEqual(next(case_audit({"e": data["e"]}))["negative_case"], 1)
        self.assertAlmostEqual(row["paid_to_case"], 30 / 200)
        self.assertAlmostEqual(row["case_estimate_development"], 160 / 200)
        payment, close = project_case(200, factors["a"], 1, 2)
        self.assertAlmostEqual(payment[0], 30)
        self.assertAlmostEqual(close, 130)
        self.assertAlmostEqual(math.fsum(payment) + close, 200 * row["case_estimate_development"])

    def test_future_bulk_and_missing_targets_do_not_change_pce_fit(self):
        grouped = {e: {key: dataclasses.replace(cell, bulk=0) for key, cell in grid.items()}
                   for e, grid in fixture().items()}
        cutoff = 2005
        altered = {e: {key: dataclasses.replace(cell, bulk=-9e9, paid=1e9, reported=-1e9)
                       if cell.calendar > cutoff else cell for key, cell in grid.items()}
                   for e, grid in grouped.items()}
        del altered["1"][(2005, 7)]
        original = rolling_fold(grouped, cutoff, draws=7, enable_pce=True)
        updated = rolling_fold(altered, cutoff, draws=7, enable_pce=True)
        for key in ("pce_factor_diagnostics", "pce_case_diagnostics", "pce_forecasts"):
            self.assertTrue(original[key])
            self.assertEqual(original[key], updated[key])
        self.assertTrue(any(x["model"] == "paid_pce" for x in updated["target_exclusions"]))

    def test_unverified_bulk_does_not_impute_case(self):
        result = rolling_fold(fixture(), 2005, draws=7, enable_pce=True)
        self.assertFalse(result["pce_forecasts"])
        pce = [row for row in result["method_exclusions"] if row["model"] == "paid_pce"]
        self.assertTrue(pce)
        self.assertTrue(all(row["reason"] == "missing opening bulk" for row in pce))
