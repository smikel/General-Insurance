from collections import defaultdict
from dataclasses import replace
import csv
import os
from pathlib import Path
import tempfile
import unittest

from general_insurance.reserving.core import parse
from general_insurance.reserving_assumptions.external import SPECS, evaluate, future_rows, payload, run


class TransferCheck(unittest.TestCase):
    def test_future_outcome_not_available_before_maturity(self):
        self.assertEqual(future_rows([None], {}, 2007, 2007), [])

    def test_fail_closed_source_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path / "private-auto.csv").write_bytes(b"placeholder")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                payload(SPECS[0], path)

    @unittest.skipUnless(os.getenv("GI_RESERVING_EXTERNAL_DIR"), "Set official pinned CSV directory")
    def test_real_frozen_outcomes_and_provenance(self):
        inputs = Path(os.environ["GI_RESERVING_EXTERNAL_DIR"])
        grids = parse(payload(SPECS[0],inputs))
        # Remove all final outcome information without altering observed
        # decision history; the selected method must be identical.
        withheld = {e:{k:replace(c,paid=c.paid+50_000) if c.calendar>=2008 else c
                       for k,c in cells.items()} for e,cells in grids.items()}
        original, perturbed = evaluate(grids), evaluate(withheld)
        self.assertEqual(original["decisions"], perturbed["decisions"])
        self.assertEqual(original["decision_evidence"], perturbed["decision_evidence"])
        self.assertNotEqual(original["frozen_outcome_rows"], perturbed["frozen_outcome_rows"])
        with tempfile.TemporaryDirectory() as d:
            p = run(Path(d),inputs)
            self.assertEqual(p, run(Path(d),inputs))
            def read(name):
                with (p/f"{name}.csv").open(encoding="utf-8-sig",newline="") as f:
                    return list(csv.DictReader(f))
            latest = [r for r in read("next_year_scorecard") if r["cutoff"]=="2007" and r["maturity_bucket"]=="all"]
            self.assertEqual(len(latest), 8)
            matched = defaultdict(dict)
            for r in read("frozen_outcome_rows"):
                self.assertEqual(r["label_calendar"], "2008")
                matched[r["line"],r["entity"],r["origin"]][r["rule"]] = r
            self.assertEqual(len(matched), 636+436)
            for pool in matched.values():
                self.assertEqual(len(pool), 4)
                self.assertEqual(len({r["actual_paid"] for r in pool.values()}), 1)
            for r in latest:
                cohort = [pool[r["rule"]] for key,pool in matched.items() if key[0]==r["line"]]
                absolute_cash = sum(abs(float(row["actual_paid"])) for row in cohort)
                self.assertAlmostEqual(float(r["wape"]),sum(abs(float(row["error"])) for row in cohort)/absolute_cash)
            decisions = {r["line"]:r["selected_rule"] for r in read("decisions") if r["outer_cutoff"]=="2007"}
            self.assertEqual(decisions, {"private-auto":"latest_3", "workers-comp":"all_history"})


if __name__ == "__main__":
    unittest.main()
