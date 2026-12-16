"""Leakage, audit and arithmetic checks for the deterministic reserving workflow."""
import dataclasses
import math
import os
from pathlib import Path
import tempfile
import unittest

from general_insurance.reserving.__main__ import csv_bytes, immutable_write, main
from general_insurance.reserving.core import AS_OF, Indication, development, fit, freeze, parse, score_backtest
from general_insurance.reserving.judgement import JUDGEMENT, overlays, selection


def artificial():
    rows = ["GRCODE,AccidentYear,DevelopmentYear,DevelopmentLag,CumPaidLoss,IncurredLosses,EarnedPremNet"]
    for entity in (100, 200, 300):
        for year in range(1998, 2008):
            for lag in range(1, 11):
                rows.append(f"{entity},{year},{year+lag-1},{lag},{(entity + year - 1998)*lag},"
                            f"{(entity+year-1998)*(lag+1)},3000")
    return ("\n".join(rows) + "\n").encode()


def row(**changes):
    base = {"parameter": "elr", "entity": "100", "origin": "*", "model": "paid_bf",
            "value": "0.8", "unit": "ratio", "effective_date": AS_OF, "available_as_of": "2007-01-01",
            "expires": "", "rationale": "Review assumed maturity", "evidence": "local reference",
            "reviewer_role": "actuary", "status": "accepted"}
    return {**base, **changes}


class ReservingTests(unittest.TestCase):
    def test_known_example(self):
        from general_insurance.reserving.core import Cell
        observed = {(y, lag): Cell(y, lag, y+lag-1, value, value, 400)
                    for y, vals in enumerate(((100, 150, 180), (120, 180), (140,)), 1998)
                    for lag, value in enumerate(vals, 1)}
        fac, audit = development(observed, "paid")
        self.assertAlmostEqual(fac[1], 1.5)
        self.assertAlmostEqual(fac[2], 1.2)
        def forecasts(elr):
            rows = [Indication("1", y, "paid_cl" if elr is None else "paid_bf", v, v, 400, lag,
                               math.prod(fac[k] for k in range(lag, 3)),
                               fac.get(lag, 1), elr)
                    for y, (lag, v) in enumerate(((3, 180), (2, 180), (1, 140)), 1998)]
            return sum(i.projected() - i.paid for i in rows)
        self.assertAlmostEqual(forecasts(None), 148)
        self.assertAlmostEqual(forecasts(0.6), 146.6666666666667)
        self.assertFalse(audit[2]["accepted"])

    def test_future_sentinel_and_reverse_order_cannot_change_fit(self):
        original = parse(artificial())
        train, hold, population = freeze(original)
        fitted = fit(train)
        perturbed = {}
        for code, grid in reversed(list(original.items())):
            perturbed[code] = {
                key: dataclasses.replace(c, premium=10**12, paid=10**12, reported=-10**12)
                if c.calendar > 2007 else c for key, c in reversed(list(grid.items()))
            }
        new_train, new_hold, new_population = freeze(perturbed)
        self.assertEqual(population, new_population)
        self.assertEqual(fitted, fit(new_train))
        existing = score_backtest(fitted[0], hold)
        new = score_backtest(fitted[0], new_hold)
        self.assertTrue(any(a["actual"] != b["actual"] for a, b in zip(existing, new)))
        self.assertEqual([x["projected"] for x in existing], [x["projected"] for x in new])

    def test_scope_proposal_and_undo_without_mutating_baseline(self):
        indications = fit(freeze(parse(artificial()))[0])[0]
        baseline = selection(indications, {})
        only_proposed = row(status="proposed", entity="300")
        _, active = overlays(csv_bytes([row(), only_proposed], JUDGEMENT), indications)
        bridge = selection(indications, active)
        self.assertTrue(any(a["selected_unpaid"] != b["selected_unpaid"] for a, b in zip(baseline, bridge)))
        for src, result in zip(baseline, bridge):
            if result["entity"] != "100" or result["model"] != "paid_bf":
                self.assertEqual(src, result)
        tail = row(parameter="tail", value="1.10", unit="factor")
        _, combined = overlays(csv_bytes([row(), tail], JUDGEMENT), indications)
        with_tail = selection(indications, combined)
        for b in with_tail:
            self.assertAlmostEqual(b["elr_impact"] + b["tail_impact_including_interaction"], b["total_impact"])
        self.assertEqual(baseline, selection(indications, overlays(None, indications)[1]))

    def test_expiry_late_scope_and_conflict(self):
        indications = fit(freeze(parse(artificial()))[0])[0]
        for changes in ({"available_as_of": "2008-01-01"}, {"expires": "2007-01-01"},
                        {"entity": "999"}, {"unit": "%"}, {"effective_date": "2006-12-31"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                overlays(csv_bytes([row(**changes)], JUDGEMENT), indications)
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            overlays(csv_bytes([row(), row(entity="*", origin="2007")], JUDGEMENT), indications)

    def test_incomplete_and_negative_values_not_zero_filled(self):
        grids = parse(artificial())
        grids["100"].pop((1998, 10))
        train, hold, pop = freeze(grids)
        self.assertNotIn("100", train)
        self.assertNotIn("100", hold)
        self.assertEqual(pop[0]["cells"], 99)
        grids = parse(artificial())
        c = grids["100"][(1998, 2)]
        grids["100"][(1998, 2)] = dataclasses.replace(c, paid=0)
        _, audit = development(freeze(grids)[0]["100"], "paid")
        self.assertEqual(audit[0]["negative_increments"], 1)
        self.assertEqual(audit[0]["pairs"], 9)

    def test_invalid_shape_and_nonfinite_input(self):
        raw = artificial()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            parse(raw + raw.splitlines()[1] + b"\n")
        with self.assertRaisesRegex(ValueError, "Non-finite"):
            parse(raw.replace(b",100,200,3000", b",NaN,200,3000", 1))


class FilesystemAcceptance(unittest.TestCase):
    def test_immutable_writer_reuses_exact_output_and_refuses_changed_output(self):
        with tempfile.TemporaryDirectory() as workspace:
            out = Path(workspace) / "baseline"
            immutable_write(out, {"check.csv": b"original"})
            immutable_write(out, {"check.csv": b"original"})
            with self.assertRaisesRegex(ValueError, "Immutable output mismatch"):
                immutable_write(out, {"check.csv": b"changed"})
            self.assertEqual((out / "check.csv").read_bytes(), b"original")

    @unittest.skipUnless(os.environ.get("GI_RESERVING_REAL_CSV"), "requires pinned CAS CSV")
    def test_official_csv_cli_and_local_selection(self):
        import csv
        import json
        source = os.environ["GI_RESERVING_REAL_CSV"]
        with tempfile.TemporaryDirectory() as workspace:
            root = Path(workspace)
            args = ["--input", source, "--as-of", AS_OF, "--out", str(root)]
            self.assertEqual(main(args), 0)
            base, = (root / "baselines").iterdir()
            baseline = (base / "baseline_indications.csv").read_bytes()
            manifest = json.loads((base / "run_manifest.json").read_text())
            self.assertEqual((manifest["count_complete_entities"], manifest["count_incomplete_entities"]), (137, 20))
            self.assertEqual((manifest["count_eligible_fit_cells"], manifest["count_eligible_withheld_cells"]), (7535, 6165))
            self.assertGreater(manifest["count_withheld_predictions"], 0)
            cases = list(csv.DictReader(baseline.decode("utf-8-sig").splitlines()))
            picked = next(r for r in cases if r["model"] == "paid_bf" and int(r["lag_at_cutoff"]) < 10)
            judgement = root / "local.csv"
            judgement.write_bytes(csv_bytes([row(entity=picked["entity"], origin=picked["origin"],
                                                parameter="tail", unit="factor", value="1.12")], JUDGEMENT))
            self.assertEqual(main(args + ["--judgements", str(judgement)]), 0)
            selected, = (root / "selections").iterdir()
            with (selected / "selection_bridge.csv").open(encoding="utf-8-sig", newline="") as stream:
                changed = [r for r in csv.DictReader(stream) if float(r["total_impact"]) != 0]
            self.assertEqual(len(changed), 1)
            self.assertEqual(main(args), 0)
            self.assertEqual((base / "baseline_indications.csv").read_bytes(), baseline)


if __name__ == "__main__":
    unittest.main()
