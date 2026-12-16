import csv
from dataclasses import replace
import math
import os
from pathlib import Path
import tempfile
import unittest

from general_insurance.reserving.pce_next_year import (
    FALLBACK, PAID_CL, PCE, PEER_CL, audit_fold, main, rollup,
)

from test_reserving_rolling import fixture


class PceNextYearTests(unittest.TestCase):
    def test_final_cash_case_and_missing_labels_do_not_affect_forecast_support(self):
        data = {e: {k: replace(cell, bulk=0.) for k, cell in grid.items()}
                for e, grid in fixture().items()}
        final = 2007
        perturbed = {e: {k: replace(c, bulk=-1e7, paid=1e8, reported=-1e8)
                         if c.calendar > final else c for k, c in grid.items()}
                     for e, grid in data.items()}
        del perturbed["1"][(2007, 2)]
        old, new = [audit_fold(g, final) for g in (data, perturbed)]
        for table in ("as_of_population", "as_of_forecasts", "local_cl_links", "peer_links"):
            self.assertTrue(old[table])
            self.assertEqual(old[table], new[table])
        self.assertNotEqual(old["scorecard"], new["scorecard"])
        row = next(r for r in new["assessment_rows"] if (r["entity"], r["origin"]) == ("1", 2007))
        self.assertIsNone(row["signed_paid_change"])
        self.assertIsNotNone(row[PCE])
        self.assertEqual(row["target_calendar"], 2008)

    def test_one_year_needs_one_link_not_entire_ladder(self):
        # At 2004 the oldest supportable next link is 6→7. Age 6 must still
        # get a forecast when age 7→8 has not occurred before valuation.
        g = {e: {k: replace(cell, bulk=0.) for k, cell in grid.items()}
             for e, grid in fixture().items()}
        f = audit_fold(g, 2004)
        sixth = next(r for r in f["as_of_forecasts"] if (r["entity"], r["lag_at_cutoff"]) == ("4", 6))
        seventh = next(r for r in f["as_of_forecasts"] if (r["entity"], r["lag_at_cutoff"]) == ("4", 7))
        self.assertEqual((sixth["origin"], sixth["target_calendar"]), (1999, 2005))
        self.assertAlmostEqual(sixth[PAID_CL], 4.)
        self.assertAlmostEqual(sixth[PCE], 4.)
        self.assertAlmostEqual(sixth[PEER_CL], 4.)
        self.assertAlmostEqual(sixth["pce_closing_case_proxy"], 4.)
        self.assertIsNone(seventh[PAID_CL])
        self.assertIsNone(seventh[PCE])

    def test_scorecard_pairs_and_fixed_fallback(self):
        # Negative recorded cash can arise from recoveries or revisions. It
        # remains signed, with its magnitude in the denominator.
        scenarios = [(100, 80, 25, 35), (5, -15, None, None), (None, 40, 33, 38), (30, None, 10, 20)]
        rows = [{"entity": str(i), "maturity": "1", "pce_exclusion": "",
                 PAID_CL: cl, "signed_paid_change": cash, PCE: pce, PEER_CL: peer}
                for i, (cl, cash, pce, peer) in enumerate(scenarios)]
        coverage, scores = rollup(rows)
        self.assertEqual((coverage[0]["cl_scored"], coverage[0]["common_scored"]), (2, 1))
        self.assertAlmostEqual(coverage[0]["common_share_of_cl_cash"], 80 / 95)
        self.assertEqual(coverage[0]["missing_future"], 1)
        rates = {(r["population"], r["model"]): r for r in scores if r["maturity"] == "All"}
        self.assertEqual(rates["all_cl_scoreable", PAID_CL]["signed_actual"], 65)
        self.assertAlmostEqual(rates["all_cl_scoreable", PAID_CL]["wape"], 40 / 95)
        self.assertAlmostEqual(rates["all_cl_scoreable", FALLBACK]["wape"], 75 / 95)
        self.assertAlmostEqual(rates["pce_cl_overlap", PCE]["signed_bias"], -55.)
        self.assertAlmostEqual(rates["pce_and_both_cl_overlap", PEER_CL]["wape"], 45 / 80)

    @unittest.skipUnless(os.getenv("GI_RESERVING_EXTERNAL_DIR"), "requires two pinned public CAS CSVs")
    def test_both_actual_lines_entry_point_and_reconciliation(self):
        with tempfile.TemporaryDirectory() as temp:
            args = ["--input-dir", os.environ["GI_RESERVING_EXTERNAL_DIR"], "--out", temp]
            self.assertEqual(main(args), 0)
            run, = (Path(temp) / "pce-next-year").iterdir()

            def read(stem):
                with (run / (stem + ".csv")).open(encoding="utf-8-sig", newline="") as f:
                    return list(csv.DictReader(f))

            verified = {"private-auto": (715, .04858846, .32427474),
                        "workers-comp": (583, .18470697, .34092296)}
            rows = read("assessment_rows")
            coverage = read("coverage")
            for line, (size, cl_wape, pce_wape) in verified.items():
                comparison = [r for r in read("scorecard") if r["cutoff_year"] == "2007" and
                              r["maturity"] == "All" and r["population"] == "pce_cl_overlap" and r["line"] == line]
                common = [r for r in rows if r["cutoff_year"] == "2007" and r["line"] == line
                          and all(r[name] != "" for name in ("signed_paid_change", PAID_CL, PCE))]
                self.assertEqual(len(common), size)
                self.assertEqual({c["target_calendar"] for c in common}, {"2008"})
                amount = math.fsum(abs(float(c["signed_paid_change"])) for c in common)
                self.assertEqual(len(comparison), 2)
                for score, expected in zip(comparison, (cl_wape, pce_wape)):
                    errors = [float(c[score["model"]]) - float(c["signed_paid_change"]) for c in common]
                    exact = math.fsum(abs(x) for x in errors) / amount
                    self.assertAlmostEqual(float(score["wape"]), exact)
                    self.assertAlmostEqual(float(score["wape"]), expected, places=7)
                    self.assertAlmostEqual(float(score["signed_bias"]), math.fsum(errors))
                self.assertTrue(any(r["cutoff_year"] == "2007" and r["line"] == line and
                                    r["maturity"] == "7–9" and int(r["common_scored"]) > 100 for r in coverage))
            self.assertEqual(main(args), 0)
            self.assertEqual(list((Path(temp) / "pce-next-year").iterdir()), [run])
