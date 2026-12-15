"""Acceptance tests for retrospective rolling as-of masks and paired scoring."""
import csv
import dataclasses
import os
from pathlib import Path
import tempfile
import unittest

from general_insurance.reserving.__main__ import main
from general_insurance.reserving.core import Cell, RECTANGLE
from general_insurance.reserving.rolling import CUTOFFS, ENDPOINT, paired_changes, rolling_fold, rolling_freeze


def fixture():
    return {str(n): {(y, a): Cell(y, a, y + a - 1, n * a, n * (a + 1), n * 50)
                     for y, a in RECTANGLE} for n in (1, 2, 3, 4)}


class RollingTests(unittest.TestCase):
    def test_future_values_availability_and_order_cannot_change_fit(self):
        for cutoff in CUTOFFS:
            source = fixture()
            changed = {key: {(y, a): c if c.calendar <= cutoff else
                             dataclasses.replace(c, paid=10**12, reported=-10**12, premium=10**12)
                             for (y, a), c in reversed(sorted(grid.items()))}
                       for key, grid in reversed(sorted(source.items()))}
            del changed["1"][cutoff, ENDPOINT]
            before, _, _ = rolling_freeze(source, cutoff)
            after, _, _ = rolling_freeze(changed, cutoff)
            self.assertEqual(before, after)
            original = rolling_fold(source, cutoff, draws=7)
            updated = rolling_fold(changed, cutoff, draws=7)
            for key in ("factor_diagnostics", "peer_priors", "method_exclusions"):
                self.assertEqual(original[key], updated[key])
            self.assertGreater(len(updated["target_exclusions"]), 0)
            keys = lambda row: (row["entity"], row["origin"], row["model"], row["target"])
            predicted = {keys(r): r["projected"] for r in original["holdout_predictions"]}
            self.assertTrue(all(r["actual_calendar"] > cutoff and r["projected"] == predicted[keys(r)]
                                for r in updated["holdout_predictions"]))

    def test_visible_gap_excludes_entity_not_future_only_gap(self):
        grouped = fixture()
        del grouped["1"][1998, 7]
        del grouped["2"][2007, 7]
        visible, future, audit = rolling_freeze(grouped, 2004)
        self.assertNotIn("1", visible)
        self.assertIn("2", visible)
        self.assertNotIn((2007, 7), future["2"])
        self.assertEqual(len(audit), 4)

    def test_paired_sensitivity_uses_identical_outcomes_and_entities(self):
        scores = []
        for entity, actual in (("11", 2), ("22", -8), ("33", 50)):
            for model, multiple in (("paid_cl", 0.3), ("paid_bf", 0.5)):
                if model == "paid_bf" and entity == "33":
                    continue
                scores.append({"target": "t", "entity": entity, "origin": 2001, "model": model,
                               "actual": actual, "error": actual * multiple})
        row, = paired_changes(scores, draws=17)
        self.assertEqual(row["matched_entities"], 2)
        self.assertEqual(row["matched_rows"], 2)
        self.assertAlmostEqual(row["wape_delta_alternative_minus_cl"], .2)
        self.assertAlmostEqual(row["bootstrap_p025"], .2)
        self.assertAlmostEqual(row["bootstrap_p975"], .2)

    def test_rolling_rejects_judgement_overlay(self):
        with self.assertRaises(SystemExit):
            main(["--rolling", "--out", "unused", "--judgements", "unused"])

    @unittest.skipUnless(os.environ.get("GI_RESERVING_REAL_CSV"), "requires pinned CAS CSV")
    def test_official_csv_rolls_four_cutoffs_with_output_audit(self):
        with tempfile.TemporaryDirectory() as temp:
            args = ["--input", os.environ["GI_RESERVING_REAL_CSV"], "--out", temp, "--rolling"]
            self.assertEqual(main(args), 0)
            run, = (Path(temp) / "rolling").iterdir()
            self.assertFalse((Path(temp) / "baselines").exists())
            def read(name):
                with (run / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
                    return list(csv.DictReader(f))
            self.assertEqual([int(x["eligible_as_of_entities"]) for x in read("folds")], [143, 139, 138, 137])
            tested = [r for r in read("matched_metrics") if r["pair"] == "paid_cl_vs_paid_bf"
                      and r["target"] == "next_year_cash_paid" and r["model"] == "paid_cl"]
            self.assertEqual([int(r["matched_n"]) for r in tested], [641, 649, 644, 635])
            pce = [r for r in read("matched_metrics") if r["pair"] == "paid_cl_vs_pce"
                   and r["target"] == "next_year_cash_paid" and r["model"] == "paid_pce"]
            self.assertEqual([int(r["matched_n"]) for r in pce], [488, 511, 519, 510])
            self.assertTrue(all(int(r["actual_calendar"]) > int(r["cutoff"][:4])
                                for r in read("holdout_predictions")))
            self.assertEqual(main(args), 0)
            self.assertEqual(list((Path(temp) / "rolling").iterdir()), [run])
