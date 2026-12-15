import csv
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from general_insurance.reserving.core import parse
from general_insurance.reserving_assumptions.selection import FIELDS, bridge, envelope, run, summarize, validate


def review(*rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=FIELDS)
    writer.writeheader()
    for i, options in enumerate(rows, 1):
        row = dict(decision_id=f"demo-{i}", entity="1767", opening_age="2", selected_factor="1.34",
                   factor_set_sha256="a"*64, effective_date="2007-12-31", evidence_available_as_of="2007-12-31",
                   decision_as_of="2007-12-31", expires="", reason="Test sensitivity",
                   evidence="Retrospective research scenario only", reviewer_role="actuary", status="accepted")
        writer.writerow({**row, **options})
    return stream.getvalue().encode()


class FactorSelection(unittest.TestCase):
    def test_dated_scope_and_checksum(self):
        available = {("1767", 2), ("1767", 3), ("999", 2)}
        audit, active = validate(review({}, {"entity": "*", "status": "proposed"}), 2007, "a"*64, available)
        self.assertEqual(active, {("1767", 2): (1.34, "demo-1")})
        self.assertEqual([r["applied"] for r in audit], [True, False])
        failures = [({"entity": "222"}, "No supported"), ({"opening_age": "7"}, "Opening age"),
                    ({"factor_set_sha256": "b"*64}, "SHA-256 mismatch"),
                    ({"decision_as_of": "2008-01-01"}, "late evidence or decision"),
                    ({"evidence_available_as_of": "2008-01-01"}, "late evidence or decision"),
                    ({"expires": "2007-12-30"}, "expired"), ({"selected_factor": "NaN"}, "Non-finite"),
                    ({"evidence": ""}, "require an evidence")]
        for row, reason in failures:
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, reason):
                validate(review(row), 2007, "a"*64, available)
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            validate(review({}, {"entity": "*"}), 2007, "a"*64, available)

    def test_link_interaction_order(self):
        cohort = [dict(entity="1767", origin=2006, maturity=2, target_lag=4, target="sample", opening_paid=200.,
                       expected_paid=200*(1.2*1.1-1))]
        factors = {("1767",2):1.2, ("1767",3):1.1}
        rows, moves = bridge(cohort, factors, {("1767",2):(1.3,"x"), ("1767",3):(1.15,"y")})
        self.assertAlmostEqual(moves[0]["incremental_judgement_impact"], 22.)
        self.assertAlmostEqual(moves[1]["incremental_judgement_impact"], 13.)
        self.assertAlmostEqual(summarize(rows,moves)[0]["signed_judgement_impact"], 35.)

    @unittest.skipUnless(os.getenv("GI_RESERVING_REAL_CSV"), "Set GI_RESERVING_REAL_CSV to the pinned CAS workbook")
    def test_real_source_immutable_matched_portfolio(self):
        raw = Path(os.environ["GI_RESERVING_REAL_CSV"]).read_bytes()
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            base = run(raw,out,2007)
            baseline = (base/"origin_bridge.csv").read_bytes()
            manifest = json.loads((base/"run_manifest.json").read_bytes())
            h = manifest["factor_set_sha256"]
            selection = review({"factor_set_sha256":h}, {"factor_set_sha256":h,"opening_age":"3","selected_factor":"1.17"},
                               {"factor_set_sha256":h,"opening_age":"4","selected_factor":"1.10","status":"proposed"})
            reviewed = run(raw,out,2007,selection)
            self.assertNotEqual(base,reviewed)
            self.assertEqual(run(raw,out,2007,selection),reviewed)
            self.assertEqual((base/"origin_bridge.csv").read_bytes(),baseline)
            self.assertEqual((reviewed/"review_input.txt").read_bytes(),selection)
            rd = lambda p: list(csv.DictReader(io.StringIO(p.read_text(encoding="utf-8-sig"))))
            stable = ["target","entity","origin","opening_paid","source_projected_cash"]
            self.assertEqual([tuple(r[k] for k in stable) for r in rd(base/"origin_bridge.csv")],
                             [tuple(r[k] for k in stable) for r in rd(reviewed/"origin_bridge.csv")])
            self.assertEqual([int(r["origins"]) for r in rd(reviewed/"portfolio_bridge.csv")],[659,648])
            self.assertTrue(all(float(r["signed_judgement_impact"])>0 for r in rd(reviewed/"portfolio_bridge.csv")))
            self.assertEqual({r["decision_id"] for r in rd(reviewed/"link_impact.csv")},{"demo-1","demo-2"})
            (reviewed/"REPORT.md").write_text("altered")
            with self.assertRaisesRegex(ValueError,"Immutable output mismatch"):
                run(raw,out,2007,selection)

    @unittest.skipUnless(os.getenv("GI_RESERVING_REAL_CSV"), "Set GI_RESERVING_REAL_CSV to the pinned CAS workbook")
    def test_later_paid_cash_not_available_at_selection(self):
        grids = parse(Path(os.environ["GI_RESERVING_REAL_CSV"]).read_bytes())
        future_changed = {e:{k:replace(c,paid=c.paid+250000) if c.calendar>2007 else c for k,c in g.items()}
                          for e,g in grids.items()}
        self.assertEqual(envelope(grids,2007), envelope(future_changed,2007))


if __name__ == "__main__":
    unittest.main()
