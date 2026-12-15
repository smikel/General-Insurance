import csv
import io
import os
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from general_insurance.reserving import ppcf_taylor, ppcf_windows as m

PAPER_PATH = os.environ.get("GI_PPCF_WC_PAPER")
CAS_PATH = os.environ.get("GI_PPCF_WC_CSV")


class TestClosureWindows(unittest.TestCase):
    def test_methods_choose_independent_rules_with_signed_scoring_and_support_gate(self):
        folds = {}
        for y in m.INNER:
            p = {"code": 1, "origin": y, "target_age": 2, "count_full": -6, "count_latest_three": -10,
                 "rate_full": 10, "rate_latest_three": 12}
            folds[y] = [p], {(1, y, 2): m.Flow(1, y, 2, -100, 0, -10)}
        count, evals = m.choose_component(folds, "count")
        cash, _ = m.choose_component(folds, "rate")
        self.assertEqual((count["selected_window"], cash["selected_window"]), ("latest_three", "full"))
        self.assertTrue(all(r["full_wape"] == .4 and r["recent_wape"] == 0 for r in evals))
        folds[1994][0][0]["count_latest_three"] = None
        count, _ = m.choose_component(folds, "count")
        self.assertEqual(count["selected_window"], "full")
        self.assertFalse(count["matched_support"])

    def test_older_diagonal_cannot_change_recent_assumptions(self):
        cutoff = m.FINAL
        hist = {(1, y, a): m.Flow(1, y, a, 80 + (1997 - y) * 2 + a, 120, 110 - 10 * a)
                for y in range(m.FIRST, cutoff + 1) for a in range(1, cutoff - y + 2)}
        before, audit = m.fit(hist, cutoff)
        changed = dict(hist)
        changed[1, 1988, 2] = replace(hist[1, 1988, 2], paid=-510, closures=-42)
        after, _ = m.fit(changed, cutoff)
        self.assertEqual(before[0]["count_latest_three"], after[0]["count_latest_three"])
        self.assertEqual(before[0]["rate_latest_three"], after[0]["rate_latest_three"])
        self.assertNotEqual(before[0]["count_full"], after[0]["count_full"])
        self.assertNotEqual(before[0]["rate_full"], after[0]["rate_full"])
        self.assertTrue(all(int(year) <= cutoff for row in audit for year in row["closing_calendars"].split(";")))
        future = m.Flow(1, cutoff, 2, 999, 99, 99)
        with self.assertRaisesRegex(ValueError, "Selection must not receive"):
            m.freeze({**hist, (1, cutoff, 2): future})
        with self.assertRaisesRegex(ValueError, "future input"):
            m.fit({**hist, (1, cutoff, 2): future}, cutoff)

    def test_scoring_uses_identical_support_and_no_invented_1998_counts(self):
        one = {"code": 671, "origin": 1997, "opening_age": 1, "target_age": 2,
               "paid_cl": -8, "fixed_ppcf": -11, "selected_ppcf": -9}
        two = {**one, "code": 38733, "fixed_ppcf": None}
        obs = {(671, 1997, 2): -10, (38733, 1997, 2): 100}
        held, metrics, coverage = m.score([one, two], obs)
        self.assertEqual([r["matched_for_score"] for r in held], [True, False])
        self.assertTrue(all(r["actual_net_closures"] is None for r in held))
        self.assertEqual(coverage["matched_abs_scope_share"], 10/110)
        self.assertEqual(coverage["negative_matched_cash"], 1)
        pairs = [r for r in metrics if r["group"] == "all"]
        self.assertEqual([r["paid_actual"] for r in pairs], [-10, -10, -10])
        self.assertEqual([r["wape"] for r in pairs], [.2, .1, .1])

    def test_protocol_published_unchanged(self):
        root = Path(__file__).resolve().parents[1]
        document = (root / "docs/tools/reserving-closure-windows.md").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(m.digest(document.split(b"\n## Run the benchmark")[0]), m.PROTOCOL_SHA)


@unittest.skipUnless(PAPER_PATH and CAS_PATH, "set GI_PPCF_WC_PAPER and GI_PPCF_WC_CSV to the original files")
class TestOriginalClosureWindows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paper = Path(PAPER_PATH).read_bytes()
        cls.cas = Path(CAS_PATH).read_bytes()
        cls.tables = m.appendix(cls.paper)
        cls.triangle, cls.opening, cls.join = m.align(cls.tables, cls.cas)

    def test_as_of_separation_with_unreadable_future_cash(self):
        output = io.StringIO(newline="")
        reader = csv.DictReader(io.StringIO(self.cas.decode("ascii"), newline=""))
        writer = csv.DictWriter(output, fieldnames=reader.fieldnames)
        writer.writeheader()
        altered = 0
        for r in reader:
            if int(r["DevelopmentYear"]) > m.FINAL and int(r["GRCODE"]) in m.CODES:
                r["CumPaidLoss_D"] = "this future field is intentionally unreadable"
                altered += 1
            writer.writerow(r)
        changed = output.getvalue().encode("ascii")
        self.assertGreater(altered, 0)
        with patch.multiple(m, CAS_SIZE=len(changed), CAS_SHA=m.digest(changed)):
            triangle, opening, audit = m.align(self.tables, changed)
        self.assertEqual((triangle, opening, audit), (self.triangle, self.opening, self.join))
        self.assertEqual(m.freeze(triangle), m.freeze(self.triangle))
        with self.assertRaises(ValueError):
            m.open_outcome(changed, opening)

    def test_existing_ppcf_reference_agrees_when_windows_are_full(self):
        forecasts, *_ = m.freeze(self.triangle)
        for g in m.CODES:
            acts = {(y, a): ppcf_taylor.Flow(y, a, x.paid, x.closures)
                    for (entity, y, a), x in self.triangle.items() if entity == g and a <= 5}
            old, _, _ = ppcf_taylor.fit(acts, m.FINAL)
            lookup = {r["origin"]: r for r in old}
            for row in (r for r in forecasts if r["code"] == g):
                prev = lookup[row["origin"]]
                self.assertAlmostEqual(row["paid_cl"], prev["paid_cl"])
                self.assertAlmostEqual(row["fixed_ppcf"], prev["ppcf"])
                self.assertAlmostEqual(row["selected_ppcf"] - row["fixed_ppcf"],
                                       row["count_effect_vs_fixed"] + row["cash_intensity_effect_vs_fixed"])

    def test_immutable_pack_against_original_1998_payments(self):
        self.assertEqual(sum(r["exact_paid_cells"] for r in self.join), 220)
        self.assertEqual(sum(r["signed_report_count_decreases"] for r in self.join), 22)
        with TemporaryDirectory() as temp:
            target = Path(temp) / "result"
            got = m.run(self.paper, self.cas, target)
            self.assertEqual(m.run(self.paper, self.cas, target), got)
            self.assertEqual(got["freeze_sha256"], "c3e8e60219d68849f0debe2007278709293f228cb5e60d5ee092ba0dcb7c29f2")
            self.assertFalse(got["distinct_recency_supported"])
            self.assertEqual(got["coverage"]["matched_rows"], 16)
            with (target / "metrics.csv").open(encoding="utf-8-sig", newline="") as fh:
                rows = {r["model"]: r for r in csv.DictReader(fh) if r["group"] == "all"}
            self.assertTrue(all(int(r["paid_actual"]) == 114_040 for r in rows.values()))
            self.assertAlmostEqual(float(rows["paid_cl"]["wape"]), .11378319515786402, places=12)
            self.assertAlmostEqual(float(rows["fixed_ppcf"]["wape"]), .2139957196518813, places=12)
            self.assertAlmostEqual(float(rows["selected_ppcf"]["wape"]), .1261858706891451, places=12)
            (target / "REPORT.md").write_text("altered")
            with self.assertRaisesRegex(ValueError, "Immutable output mismatch"):
                m.run(self.paper, self.cas, target)


if __name__ == "__main__":
    unittest.main()
