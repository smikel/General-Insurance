import unittest
from dataclasses import replace
from unittest.mock import patch

from general_insurance import reserving_gbm as gbm
from general_insurance.reserving.core import Cell, RECTANGLE
from general_insurance.reserving.rolling import rolling_freeze


def grids():
    groups = {}
    for i in range(28):
        code = str(100 + i)
        groups[code] = {
            (origin, age): Cell(origin, age, origin + age - 1, i + 10 + age * 10,
                                i + 20 + age * 11, 100.0 + i)
            for origin, age in RECTANGLE
        }
    # A valid negative age-to-age paid movement and extreme endpoint premium.
    cell = groups["100"][1998, 2]
    groups["100"][1998, 2] = replace(cell, paid=10.0, premium=10_000.0)
    return groups


class VisibleHistoryTest(unittest.TestCase):
    def test_no_history_changes_when_future_values_are_replaced(self):
        g = grids()
        years = (2004, 2005, 2006, 2007)
        for cutoff in years:
            shifted = {name: {k: replace(c, paid=c.paid + 9_000_000, premium=c.premium * 99)
                              if c.calendar > cutoff else c
                              for k, c in grid.items()} for name, grid in g.items()}
            for target in gbm.TARGETS:
                first, live = gbm.visible_rows(g, cutoff, target)
                self.assertTrue(first)
                self.assertTrue(live)
                self.assertEqual((first, live), gbm.visible_rows(shifted, cutoff, target))
                self.assertLessEqual(max(r.target_calendar for r in first), cutoff)
                self.assertTrue(all(r.calendar == cutoff and r.signed_cash is None for r in live))
        labels, _ = gbm.visible_rows(g, 2004, gbm.NEXT)
        example = next(r for r in labels if (r.entity, r.origin, r.age) == ("100", 1998, 1))
        self.assertEqual(example.signed_cash, -10)
        self.assertEqual(example.premium, 100)
        self.assertEqual(example.x[1:3], (0.2, 0.0))

    def test_held_group_train_and_predict_are_disjoint(self):
        g, _, _ = rolling_freeze(grids(), 2007)
        picks = []

        def fake(train, predict):
            picks.append(({gbm.group_for(r.entity) for r in train},
                          {gbm.group_for(r.entity) for r in predict}))
            return [-0.25] * len(predict)

        with patch.object(gbm, "train_gbm", fake):
            forecasts, support = gbm.gbm_forecasts(g, 2007)
        self.assertEqual(len(picks), 2 * (gbm.GROUPS + 1))
        for i, (trained, held) in enumerate(picks):
            if i % (gbm.GROUPS + 1):
                self.assertTrue(trained.isdisjoint(held))
        self.assertEqual(sum(r["status"] == "fit" for r in support), len(picks))
        self.assertTrue(all(r["projected"] < 0 for r in forecasts.values()))

    def test_exact_common_method_cohort_and_signed_outcomes(self):
        with patch.object(gbm, "train_gbm", side_effect=lambda train, live: [-0.1] * len(live)):
            result = gbm.compare_cutoff(grids(), 2007, draws=9)
        by_row = {}
        for r in result["holdout_predictions"]:
            key = r["entity"], r["origin"], r["target"]
            by_row.setdefault(key, []).append(r)
        self.assertTrue(by_row)
        self.assertTrue(all({r["model"] for r in rows} == set(gbm.MODELS) and
                            len({r["actual"] for r in rows}) == 1 for rows in by_row.values()))
        self.assertTrue(all(r["paired_cl_bf_rows"] == r["matched_all_rows"] > 0
                            for r in result["coverage"]))
        test = {r["model"]: r for r in result["matched_metrics"] if r["target"] == gbm.NEXT}
        self.assertEqual(test["gbm_held_entity"]["negative_forecast_rows"],
                         test["gbm_held_entity"]["matched_n"])
        self.assertLess(test["gbm_held_entity"]["bias_total"], 0)
        self.assertEqual(len(result["paired_wape_sensitivity"]), 4)


if __name__ == "__main__":
    unittest.main()
