"""Assumptions: volume windows, as-of constraints, abstention and real CLI."""
import csv
import dataclasses
import os
from pathlib import Path
import tempfile
import unittest

from general_insurance.reserving.core import Cell, RECTANGLE
from general_insurance.reserving_assumptions.__main__ import main
from general_insurance.reserving_assumptions.model import (
    CUTOFFS, PRIMARY, RULES, choose_rule, fit, score, select_link,
)


def prior_errors(values, labels=(2005, 2006, 2007)):
    return {year - 1: [{"target": PRIMARY, "entity": str(n), "origin": year - 3, "bucket": "ages_3_4",
                      "rule": rule, "label_calendar": year, "actual_paid": 100,
                      "error": err if n % 2 == 0 else -err}
                     for n in range(30) for rule, err in zip(RULES, values)] for year in labels}


class AssumptionTests(unittest.TestCase):
    def test_eligible_closing_window_weighted_ratio_and_signed_movement(self):
        p = [(2001, 20, 40), (2002, 30, 40), (2003, 10, 70), (2004, 0, 999),
             (2005, 50, 30), (2006, 100, 140), (2007, 200, 220), (2008, 1, 10000)]
        selected = select_link(p, "latest_3", 2007)
        self.assertEqual(selected["closing_years"], "2005;2006;2007")
        self.assertEqual((selected["weighted_numerator"], selected["weighted_denominator"]), (390, 350))
        self.assertEqual(selected["signed_decreases_included"], 1)
        self.assertEqual(selected["nonpositive_opening_excluded"], 1)
        recency = select_link(p, "half_life_3", 2007)
        self.assertAlmostEqual(recency["weighted_denominator"], sum(
            a * 2**(-(2007-year)/3) for year,a,_ in p if a > 0 and year <= 2007))
        self.assertFalse(select_link(p[:2], "all_history", 2007)["accepted"])

    def test_future_numbers_and_availability_cannot_change_fit_or_mature_scores(self):
        orig = {str(n): {(y,j): Cell(y,j,y+j-1,n*(y-1990)*j,0,0) for y,j in RECTANGLE} for n in range(1,5)}
        transformed = {e:{k: dataclasses.replace(c, paid=-5e9) if c.calendar > 2006 else c
                          for k,c in reversed(list(v.items()))}
                       for e,v in reversed(list(orig.items()))}
        del transformed["1"][(2006,7)]
        a, b = fit(orig,2006), fit(transformed,2006)
        self.assertTrue(a["forecasts"])
        self.assertEqual(a,b)
        past = fit(orig,2005)["forecasts"]
        self.assertEqual(score(past, orig, observed_through=2006), score(past, transformed, observed_through=2006))
        self.assertNotEqual(score(a["forecasts"], orig, observed_through=9999),
                            score(a["forecasts"], transformed, observed_through=9999))

    def test_abstention_for_tie_insufficient_folds_or_thin_coverage(self):
        rec, _ = choose_rule(prior_errors([50,50,50,50]), 2007)
        self.assertEqual(rec["status"], "no_stable_material_improvement")
        self.assertEqual(rec["selected_rule"], "all_history")
        rec, _ = choose_rule(prior_errors([50,1,1,1]), 2006)
        self.assertEqual(rec["status"], "too_few_mature_supported_folds")
        rows = prior_errors([50,1,1,1])
        for vintage in rows:
            rows[vintage] = [r for r in rows[vintage] if r["rule"] != "latest_3" or r["entity"] != "0"]
        rec, _ = choose_rule(rows, 2007)
        self.assertEqual(rec["status"], "too_few_mature_supported_folds")

    def test_meaningful_gain_tie_break_and_future_selection_sentinel(self):
        histories = prior_errors([50,45,45,.1], labels=(2005, 2006, 2007))
        for vintage in histories:
            for row in histories[vintage]:
                if row["rule"] == "latest_3":  # globally better but biased across portfolio
                    row["error"] = 35
        chosen, _ = choose_rule(histories, 2007)
        self.assertEqual(chosen["selected_rule"], "latest_5")
        late = prior_errors([50,50,0,50], labels=(2008,))[2007]
        rows = dict(histories)
        rows[2006] = rows[2006] + late
        rows[2007] = late
        self.assertEqual(choose_rule(histories, 2007), choose_rule(rows, 2007))

    @unittest.skipUnless(os.environ.get("GI_RESERVING_REAL_CSV"), "requires pinned CAS source bytes")
    def test_real_roll_with_readback(self):
        source = os.environ["GI_RESERVING_REAL_CSV"]
        with tempfile.TemporaryDirectory() as directory:
            argv = ["--input",source,"--out",directory]
            self.assertEqual(main(argv),0)
            run, = (Path(directory) / "reserving_assumptions").iterdir()
            with (run/"recommendation.csv").open(encoding="utf-8-sig",newline="") as f:
                decisions = list(csv.DictReader(f))
            self.assertEqual(tuple(int(r["outer_cutoff"]) for r in decisions), CUTOFFS)
            self.assertEqual({r["selected_rule"] for r in decisions}, {"all_history"})
            self.assertEqual(decisions[-1]["status"], "no_stable_material_improvement")
            with (run/"matched_scorecard.csv").open(encoding="utf-8-sig",newline="") as f:
                match = [r for r in csv.DictReader(f) if r["cutoff"]=="2007"
                         and r["target"]==PRIMARY and r["maturity_bucket"]=="all"]
            self.assertEqual(len(match),4)
            self.assertEqual({r["matched_rows"] for r in match},{"658"})
            baseline = next(r for r in match if r["rule"] == RULES[0])
            self.assertAlmostEqual(float(baseline["wape"]), .2283, places=4)
            self.assertEqual(main(argv),0)
