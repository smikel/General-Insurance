import json
import unittest

import numpy as np
import pandas as pd

from general_insurance.retail.cli import BRIDGE_COLUMNS, INDICATION_COLUMNS, csv_bytes, csv_records, json_bytes, scenario_outputs, sha
from general_insurance.retail.data import CATEGORICAL, NUMERIC, FREQ_COLUMNS, FREQ, parse_arff, partitions, reconcile, verify
from general_insurance.retail.model import metric, per_row_deviance
from general_insurance.retail.scenario import FIELDS, bridge, validate


def risk_data():
    raw = {"IDpol": [1, 2, 3, 4, 5], "ClaimNb": [0, 2, 1, 2, 0], "Exposure": [1, .4, .6, 1, 1.5]}
    raw.update({c: ["R1"] * 5 for c in CATEGORICAL})
    raw.update({c: [1, 2, 3, 4, 5] for c in NUMERIC})
    return (pd.DataFrame(raw),
            pd.DataFrame({"IDpol": [2, 2, 4, 55], "ClaimAmount": [10, 30, 20, 99]}))


def sensitivity(**changes):
    row = dict.fromkeys(FIELDS, "")
    row.update(parameter="trend", scope="R1", value="0.05", unit="proportion", effective_from="2026-01-01",
               effective_to="2026-12-31", available_as_of="2025-12-31", rationale="illustration",
               evidence="hypothetical", review_role="pricing_actuary", decision="approved")
    row.update(changes)
    return row


class RetailDataTests(unittest.TestCase):
    def test_reconciliation_never_imputes_missing_positive_as_zero(self):
        joined, audit = reconcile(*risk_data())
        rows = {r["status"]: r for r in audit}
        self.assertEqual(list(joined["loss_eligible"]), [True, True, False, False, True])
        self.assertEqual(rows["orphan_severity"]["amount"], 99)
        self.assertEqual(rows["frequency_input"]["exposure"], 4.5)
        self.assertEqual(joined["amount"].sum() + rows["orphan_severity"]["amount"], rows["severity_input"]["amount"])
        self.assertTrue(pd.isna(joined.loc[joined["IDpol"].eq(3), "amount"].iloc[0]))
        self.assertEqual(rows["exposure_above_one_retained"]["policy_keys"], 1)

    def test_bad_source_fails_closed(self):
        f, s = risk_data()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            reconcile(pd.concat([f, f.iloc[:1]]), s)
        with self.assertRaisesRegex(ValueError, "Checksum"):
            verify(b"fake", FREQ)
        with self.assertRaisesRegex(ValueError, "schema"):
            parse_arff(b"@attribute IDpol numeric\n@data\n3", FREQ_COLUMNS)

    def test_policy_holdout_is_stable_and_exhaustive(self):
        f = pd.DataFrame({"IDpol": range(1, 901)})
        parts = partitions(f, 42)
        shuffled = partitions(f.sample(frac=1, random_state=8), 42)
        seen = set()
        for left, right in zip(parts, shuffled):
            self.assertEqual(set(left.IDpol), set(right.IDpol))
            self.assertFalse(set(left.IDpol) & seen)
            seen |= set(left.IDpol)
        self.assertEqual(seen, set(f.IDpol))

    def test_weighted_actual_expected_is_total_not_mean_ratio(self):
        row = metric("pure", "x", np.array([10., 100.]), np.array([20., 110.]), np.array([1., 10.]), 1.5)
        self.assertAlmostEqual(row["actual_expected"], 1010 / 1120)
        self.assertEqual(per_row_deviance(np.array([0., 2.]), np.array([1., 2.]), 1).tolist(), [2, 0])


class RetailJudgementTests(unittest.TestCase):
    def setUp(self):
        self.co = [{"scope": "R1", "policies": 2, "exposure": 2, "actual_amount": 22, "baseline_amount": 24},
                   {"scope": "R2", "policies": 1, "exposure": 10, "actual_amount": 20, "baseline_amount": 30}]

    def test_bridge_sums_amounts_and_leaves_scope_unchanged(self):
        selections, audit = validate([sensitivity(), sensitivity(parameter="credibility", value="0.5", complement="15",
                                     complement_unit="source_amount_per_exposure")],
                                    {"R1", "R2"}, "2026-12-15", "2026-12-14")
        one, two, total = bridge(self.co, selections)
        self.assertTrue(all(row["applied"] for row in audit))
        self.assertAlmostEqual(one["selected_amount"], 27.6)
        self.assertEqual(two["selected_amount"], 30)
        self.assertAlmostEqual(total["selected_rate"], 57.6 / 12)
        self.assertAlmostEqual(total["bridge_residual"], 0)

    def test_scope_conflicts_late_evidence_and_proposals(self):
        opts = ({"R1", "R2"}, "2026-12-15", "2026-12-14")
        with self.assertRaisesRegex(ValueError, "overlaps"):
            validate([sensitivity(), sensitivity(scope="ALL")], *opts)
        with self.assertRaisesRegex(ValueError, "post-cutoff"):
            validate([sensitivity(available_as_of="2026-12-15")], *opts)
        with self.assertRaisesRegex(ValueError, "not effective"):
            validate([sensitivity(effective_to="2026-11-01")], *opts)
        with self.assertRaisesRegex(ValueError, "unit"):
            validate([sensitivity(unit="EUR")], *opts)
        selected, audit = validate([sensitivity(decision="proposed")], *opts)
        self.assertEqual(selected, {})
        self.assertFalse(audit[0]["applied"])

    def test_manifest_invariants_and_blank_scenario(self):
        data = csv_bytes(self.co, INDICATION_COLUMNS)
        manifest = {"kind": "retail_public_baseline", "artifacts": {"indication_by_region.csv": sha(data)}}
        manifest["baseline_id"] = sha(json_bytes(manifest))
        before = json.dumps(manifest, sort_keys=True)
        empty = csv_bytes([], FIELDS)
        output = scenario_outputs(manifest, data, empty, "2026-12-15", "2026-12-14")
        self.assertEqual(before, json.dumps(manifest, sort_keys=True))
        self.assertEqual(csv_records(output["judgement_bridge.csv"], BRIDGE_COLUMNS)[-1]["selected_amount"], "54.0")
        with self.assertRaisesRegex(ValueError, "checksum"):
            scenario_outputs(manifest, data + b"x", empty, "2026-12-15", "2026-12-14")
        self.assertIn(b"'=1+2", csv_bytes([{"text": "=1+2"}]))


if __name__ == "__main__":
    unittest.main()
