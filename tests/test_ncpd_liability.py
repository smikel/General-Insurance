import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from general_insurance.commercial import ncpd_liability as n
from general_insurance.commercial import ncpd_drift as drift


class LiabilityTests(unittest.TestCase):
    def test_new_report_count_does_not_resolve_withheld_or_misdated_rows(self):
        band = n.LIMIT_BANDS[0]
        claims = [
            (2020, 2020, 2020, 2020, None, "PUB", "PL", band, "Trade", 3, 0, 0, 120),
            (2021, 2020, 2020, 2020, None, "PUB", "PL", band, "Trade", 1, 0, 0, -20),
            (2021, "*", 2020, 2021, None, "PUB", "PL", band, "Trade", 4, 0, 0, 9_000),
        ]
        c, audit = n.aggregate(claims, "claims")
        cell = c[2020, "PUB", band, "Trade"]
        self.assertTrue(cell.count_incomplete)
        self.assertEqual(sum(cell.values), 100)
        self.assertEqual(audit["potential_scope_unresolved_rows"], 1)

    def test_match_does_not_impute_zero_and_reports_visible_denominator(self):
        band = n.LIMIT_BANDS[0]
        policy = [
            (p, 2020, "PUB", "PL", band, occ, 100, 0, 800, 0)
            for p in range(2020, 2024) for occ in ("Matched", "No claim publication")
        ]
        claims = [
            (2020, 2020, 2020, 2020, None, "PUB", "PL", band, "Matched", 3, 0, 0, 600),
        ]
        result, audit = n.match(n.aggregate(policy, "policy")[0], n.aggregate(claims, "claims")[0])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].reports, 3)
        self.assertEqual(audit[2020]["policy_only_cells"], 1)
        self.assertEqual(audit[2020]["known_eligible_policy_weighted_risk"], 800)
        self.assertEqual(audit[2020]["paired_weighted_risk"], 400)
        with self.assertRaisesRegex(ValueError, "documented historical"):
            n.fit(result)

    def test_reweighting_split_is_additive_and_keeps_negative_movements(self):
        band = n.LIMIT_BANDS[2]

        def cell(year, group, exposure, incurred, paid):
            return n.Cohort(year, "PUB", band, group, exposure, 800, incurred, 1, paid)

        history = [cell(2010, "A", 1000, 1000, 700), cell(2010, "B", 1000, 3000, 2900),
                   cell(2010, "C", 1000, 5000, None)]
        current = [cell(2020, "A", 100, 150, 90), cell(2020, "B", 300, 990, 750),
                   cell(2020, "C", 100, 450, 0), cell(2020, "D", 100, -50, None)]
        base, selected = {"PUB": 3}, {history[0].group: 1.5, history[1].group: 3}
        eligible = {(c.year, *c.group): (c.risk, c.premium) for c in history + current}
        eligible[2020, "PUB", band, "unmatched"] = (250, 500)
        score = n.score([n.measures(c, base, selected) for c in current])
        args = (history + current, eligible, base, selected, {"fit": [2010], "test": [2020]})
        diagnostics, rows = drift.diagnose(*args, {"PUB_2020": score, "paired_all": score})
        self.assertEqual(diagnostics["shortfall"]["paired_all"]["components"], {
            "common_support_shift_aud": -400, "common_mix_shift_aud": 200,
            "within_paid_aud": -100, "within_case_movement_aud": 240, "within_unsplit_aud": 0,
            "weak_history_gap_aud": 150, "no_history_gap_aud": -350,
            "pooled_less_credibility_aud": 150,
        })
        self.assertEqual(rows[1]["within_paid_aud"], -120)
        self.assertEqual(rows[2]["support"], "weak_history")
        unmatched = diagnostics["eligible_policy_by_year_and_limit"][2020][band]["unmatched"]
        self.assertEqual(unmatched, {"weighted_risks": 250, "cells": 1, "gep_per_weighted_risk_aud": 2})
        with self.assertRaisesRegex(ValueError, "reconcile"):
            drift.diagnose(*args, {"PUB_2020": score, "paired_all": dict(score, incurred_aud=0)})

    def test_missing_payment_preserves_total_gap_without_fabricating_case_move(self):
        band = n.LIMIT_BANDS[0]
        policy = [(p, 2020, "PUB", "PL", band, "Trade", 100, 0, 800, 0) for p in range(2020, 2024)]
        claims = [(2020, 2020, 2020, 2020, None, "PUB", "PL", band, "Trade", 1, 0, 100, 450),
                  (2021, 2020, 2020, 2020, None, "PUB", "PL", band, "Trade", 0, 0, "*", -30)]
        cells, _ = n.match(n.aggregate(policy, "policy")[0], n.aggregate(claims, "claims")[0])
        self.assertIsNone(cells[0].paid)
        history = n.Cohort(2010, "PUB", band, "Trade", 100, 900, 100, 1, 50)
        row = drift._bridge(cells[0], {history.group: [history]}, 1, 1, {history.group: 1})
        self.assertFalse(row["payment_split_available"])
        self.assertEqual(row["within_unsplit_aud"], 20)
        self.assertEqual(row["within_case_movement_aud"], 0)
        self.assertEqual(row["within_paid_aud"], 0)

    def test_pin_precedes_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "bad.zip"
            source.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "Wrong APRA"):
                n.load(source, "policy")

    @unittest.skipUnless(os.environ.get("GI_NCPD_POLICY_ZIP") and os.environ.get("GI_NCPD_CLAIMS_ZIP"),
                         "set GI_NCPD_POLICY_ZIP and GI_NCPD_CLAIMS_ZIP to the official APRA archives")
    def test_public_archive_entrypoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            command = [sys.executable, "-m", "general_insurance.commercial.ncpd_liability",
                       "--policy", os.environ["GI_NCPD_POLICY_ZIP"],
                       "--claims", os.environ["GI_NCPD_CLAIMS_ZIP"], "--out", str(out)]
            subprocess.run(command, check=True, capture_output=True, text=True)
            result = json.loads((out / "result.json").read_text())
            both = result["scores"]["paired_all"]
            self.assertEqual(both["cells"], 89)
            self.assertEqual(both["incurred_aud"], 274_048_668)
            self.assertAlmostEqual(both["credibility_absolute_error_per_risk_aud"], 110.1321133)
            self.assertAlmostEqual(both["pooled_absolute_error_per_risk_aud"], 135.4454215)
            self.assertLess(both["credibility_aggregate_bias_pct"], -25)
            diag = result["retrospective_diagnostics"]
            gap = diag["shortfall"]["paired_all"]
            self.assertAlmostEqual(gap["actual_less_forecast_aud"], 80_419_815.42, places=2)
            self.assertAlmostEqual(gap["components"]["within_case_movement_aud"], 59_302_378.53, places=2)
            self.assertAlmostEqual(gap["components"]["within_paid_aud"], 25_007_978.42, places=2)
            self.assertEqual(gap["by_new_report_count_status"]["unusable"]["cells"], 12)
            self.assertEqual(gap["by_support"]["common_supported"]["cells"], 74)
            band = diag["eligible_policy_by_year_and_limit"]["2020"][n.LIMIT_BANDS[0]]
            self.assertEqual(band["matched"]["cells"], 0)
            self.assertAlmostEqual(band["unmatched"]["weighted_risks"], 152907.687)
            bridge = out / "shortfall_bridge.csv"
            self.assertEqual(hashlib.sha256(bridge.read_bytes()).hexdigest(),
                             result["output_hashes"][bridge.name])
            with bridge.open(newline="") as stream:
                detail = list(csv.DictReader(stream))
                self.assertEqual(len(detail), both["cells"])
                for row in detail:
                    self.assertAlmostEqual(sum(float(row[k]) for k in drift.COMPONENTS),
                                           float(row["actual_aud"]) - float(row["forecast_aud"]), places=2)
            self.assertAlmostEqual(result["paired_share_of_known_policy_weighted_risk"]["2020"], .77890402)
            with (out / "test_cells.csv").open(newline="") as stream:
                rows = list(csv.DictReader(stream))
                self.assertEqual({row["underwriting_year"] for row in rows}, {"2020", "2021"})
                self.assertEqual({row["product"] for row in rows}, {"PUB"})
                self.assertEqual(sum(not row["visible_new_reports"] for row in rows), 12)


if __name__ == "__main__":
    unittest.main()
