"""Cutoff, signed paid, and official-source checks for the residual GBM."""
import csv
from dataclasses import replace
import json
from math import isfinite
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from threadpoolctl import threadpool_limits

from general_insurance.reserving import lagged_paid_gbm as m


class Contract(unittest.TestCase):
    def test_parse_excludes_nonpaid_fields_entirely(self):
        raw = (b"GRCODE,AccidentYear,DevelopmentYear,DevelopmentLag,CumPaidLoss,IncurredLosses,EarnedPremNet,PostedReserves2007\n"
               b"10,1998,1998,1,2,9999,88888,5555\n")
        changed = raw.replace(b"9999,88888,5555", b"UNOBSERVED,UNKNOWN,LATER")
        self.assertEqual(m.parse_paid(raw), m.parse_paid(changed))

    def test_cl_preserves_signed_moves_and_rejects_future_cells(self):
        cells = {}
        for entity in range(1, 8):
            for year in range(1998, 2005):
                for age in (1, 2, 3):
                    a = m.Cell(str(entity), year, age, 120. - 5*age if not (year == 2004 and age == 1) else 0.)
                    cells[a.key] = a
        records, _ = m.make_anchors(m.cut(cells, 2004), 2004)
        a = records["1", 2004, 1]
        b = records["1", 2003, 2]
        self.assertEqual((a.cl, a.factor_source), (0., "own"))
        self.assertAlmostEqual(a.older_link, -5/115)
        self.assertLess(b.cl, 0.)
        with self.assertRaisesRegex(ValueError, "cannot read after"):
            m.make_anchors(cells, 2004)
        with self.assertRaisesRegex(ValueError, "cannot read a paid cell past"):
            m.training_data(cells, 2004)


@unittest.skipUnless(os.environ.get("GI_LAGGED_GBM_MEDMAL"), "requires the original CAS claims-made malpractice CSV")
class RealScheduleP(unittest.TestCase):
    def setUp(self):
        self.source = Path(os.environ["GI_LAGGED_GBM_MEDMAL"])
        self.raw = m.read_source("medical-malpractice", self.source)
        self.cells = m.parse_paid(self.raw)

    def test_future_payment_mutation_keeps_forecasts_and_training_unchanged(self):
        final = m.FINAL
        changed = {k: replace(c, paid=c.paid * 10 - 4_000_000) if c.calendar > final else c
                   for k, c in self.cells.items()}
        self.assertEqual(m.cut(self.cells, final), m.cut(changed, final))
        changed_labels = m.training_data(m.cut(changed, final), final)
        labels = m.training_data(m.cut(self.cells, final), final)
        validate = lambda rows: [(a.cell, a.cl, y, cash) for a, y, cash in rows]
        self.assertEqual(validate(changed_labels), validate(labels))
        self.assertTrue(all(y == a.cell.calendar + 1 <= final for a, y, _ in labels))
        shapes = {"compact": (m.BASE, m.RECENT)}
        with threadpool_limits(limits=1):
            latest, preds, _ = m.forecast(m.cut(self.cells, final), final, shapes)
            changed_latest, changed_preds, _ = m.forecast(m.cut(changed, final), final, shapes)
        self.assertEqual(preds, changed_preds)
        match, _ = m.assessment(self.cells, final, latest, preds, "compact")
        altered, _ = m.assessment(changed, final, changed_latest, changed_preds, "compact")
        self.assertNotEqual([row[1] for row in match], [row[1] for row in altered])
        a = next(row for row in latest.values() if isfinite(row.older_link))
        k = (a.cell.entity, a.cell.origin - 1, a.cell.age)
        old, to = self.cells[k], self.cells[k[0], k[1], k[2] + 1]
        self.assertEqual(to.calendar, a.cell.calendar)
        self.assertEqual(a.older_link, (to.paid - old.paid) / max(old.paid, m.SCALE_FLOOR))

    def test_verifies_source_and_user_cli(self):
        self.assertEqual(len(self.cells), 3290)
        with TemporaryDirectory() as folder:
            cmd = [sys.executable, "-m", "general_insurance.reserving.lagged_paid_gbm",
                   "--line", "medical-malpractice", "--input", str(self.source), "--out", folder]
            call = subprocess.run(cmd, check=True, text=True, capture_output=True)
            self.assertIn("Paid CL residual GBM", call.stdout)
            dest, = (Path(folder) / "lagged_paid_gbm_medical-malpractice").iterdir()
            manifest = json.loads((dest / "run_manifest.json").read_bytes())
            self.assertEqual(manifest["latest_tuning_outcome"], 2007)
            self.assertEqual(manifest["scored_cash_calendar"], 2008)
            self.assertFalse(manifest["repeat_final_diagonal_in_project"])
            report = (dest / "REPORT.md").read_text(encoding="utf-8")
            self.assertIn("Separate line not previously scored", report)
            self.assertIn("Current-paid GBM", report)
            with (dest / "scores.csv").open(encoding="utf-8-sig") as stream:
                final = [r for r in csv.DictReader(stream) if r["stage"] == "fixed_final" and r["cohort"] == "all"]
            self.assertEqual([r["model"] for r in final], list(m.MODELS))
            self.assertEqual({int(r["matched"]) for r in final}, {195})
            self.assertEqual({float(r["actual_cash"]) for r in final}, {420930.})
            for row, target in zip(final, (.44494723, .40485464, .40621065)):
                self.assertAlmostEqual(float(row["wape"]), target, places=6)
            tampered = Path(folder) / "wrong.csv"
            tampered.write_bytes(self.raw + b"\n")
            with self.assertRaisesRegex(ValueError, "pinned CAS"):
                m.read_source("medical-malpractice", tampered)


if __name__ == "__main__":
    unittest.main()
