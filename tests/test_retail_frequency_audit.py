from dataclasses import asdict
from unittest import TestCase
from unittest.mock import patch

import numpy as np
import pandas as pd

from general_insurance.retail.cli import (
    SPLIT_RULE, VERSION, baseline_frequency_seed, csv_bytes, json_bytes, sha, verify_recomputed_splits,
)
from general_insurance.retail.data import FREQ, SEV
from general_insurance.retail.frequency_audit import audit_frequency, selection_rows
from general_insurance.retail.model import ALPHA, split_counts


def policies():
    return pd.DataFrame({
        "IDpol": [1, 2, 3, 4, 5, 6],
        "DrivAge": [24, 25, 35, 50, 64, 65],
        "BonusMalus": [50, 51, 76, 99, 100, 101],
        "Region": ["A", "A", "B", "B", "A", "B"],
        "Exposure": [0.5, 2, 3, 0.25, 1, 0.75],
        "ClaimNb": [1, 2, 1, 0, 0, 1],
        "loss_eligible": [False, True, True, True, True, False],
    })


def baseline_manifest(split_data, **changes):
    value = dict(kind="retail_public_baseline", version=VERSION, seed=20261215,
                 split=SPLIT_RULE, model_parameters={"alpha": ALPHA},
                 dataset_inputs=[dict(**asdict(x), version=1, license="CC0", format="ARFF") for x in (FREQ, SEV)],
                 artifacts={"splits.csv": sha(split_data)})
    value.update(changes)
    value["baseline_id"] = sha(json_bytes(value))
    return value


class FrequencyAuditTests(TestCase):
    def test_split_contract_refuses_tampering_or_a_different_seed_data_contract(self):
        frame = policies()
        original = split_counts((frame, frame, frame))
        split_data = csv_bytes(original)
        manifest = baseline_manifest(split_data)
        self.assertEqual(baseline_frequency_seed(manifest, split_data), (manifest["baseline_id"], 20261215))
        with self.assertRaisesRegex(ValueError, "checksum"):
            baseline_frequency_seed(manifest, split_data + b"\n")
        with self.assertRaisesRegex(ValueError, "contract"):
            baseline_frequency_seed(baseline_manifest(split_data, split="other"), split_data)
        with self.assertRaisesRegex(ValueError, "complete"):
            baseline_frequency_seed(baseline_manifest(split_data, artifacts=[]), split_data)
        verify_recomputed_splits(split_data, original)
        with self.assertRaisesRegex(ValueError, "differ"):
            verify_recomputed_splits(split_data, split_counts((frame.iloc[1:], frame, frame)))

    def test_each_selection_view_reconciles_to_same_portfolio_and_contains_no_keys(self):
        base = policies()
        found = selection_rows((base, base, base))
        rows = [r for r in found if r["split"] == "final"]
        whole = next(r for r in rows if r["dimension"] == "portfolio")
        self.assertEqual(whole["broad_positive_policies"], 4)
        self.assertEqual(whole["paired_positive_policies"], 2)
        self.assertEqual(whole["positive_policies_retained"], 0.5)
        self.assertAlmostEqual(whole["paired_exposure"], 6.25)
        self.assertAlmostEqual(whole["excluded_exposure"], 1.25)
        for dim in ("driver_age", "bonus_malus", "driver_age_by_bonus_malus"):
            slices = [item for item in rows if item["dimension"] == dim]
            self.assertAlmostEqual(sum(x["broad_exposure_share"] for x in slices), 1)
            self.assertAlmostEqual(sum(x["paired_exposure_share"] for x in slices), 1)
            self.assertEqual(sum(x["paired_reported_claims"] for x in slices), 3)
            self.assertNotIn("IDpol", slices[0])
        no_claims = next(r for r in rows if r["dimension"] == "bonus_malus" and r["bonus_malus_band"] == "100")
        self.assertIsNone(no_claims["positive_policies_retained"])

    def test_fit_and_score_within_the_same_cohort_no_development_leak(self):
        train = policies()
        dev = train.assign(IDpol=train["IDpol"] + 10)
        final = train.assign(IDpol=train["IDpol"] + 20)
        calls = []

        def fit(frame, response, weights, model, exclusions=()):
            calls.append((frame["IDpol"].tolist(), tuple(exclusions)))
            self.assertTrue(np.allclose(response, frame["ClaimNb"] / frame["Exposure"]))
            self.assertTrue(np.allclose(weights, frame["Exposure"]))
            return lambda sample: np.full(len(sample), 0.9 if exclusions else 0.4)

        with patch("general_insurance.retail.frequency_audit.fit_glm", side_effect=fit):
            drivers, slices, _ = audit_frequency((train, dev, final), 42)
        self.assertEqual(len(calls), 8)  # Two full fits and two sets of three ablations.
        self.assertEqual([call[0] for call in calls[:4]], [train["IDpol"].tolist()] * 4)
        paired_keys = train.loc[train["loss_eligible"], "IDpol"].tolist()
        self.assertEqual([call[0] for call in calls[4:]], [paired_keys] * 4)
        self.assertEqual(len(drivers), 6)
        self.assertEqual({item["final_policies"] for item in drivers[:3]}, {6})
        self.assertEqual({item["final_policies"] for item in drivers[3:]}, {4})
        self.assertEqual({r["dimension"] for r in slices}, {"final_policy_region_slice"})
        for row in drivers:
            self.assertAlmostEqual(row["incremental_deviance"], row["drop_family_deviance"] - row["full_deviance"])
            matching = [r for r in slices if (r["cohort"], r["family"]) == (row["cohort"], row["family"])]
            self.assertAlmostEqual(sum(r["final_exposure"] * r["incremental_deviance"] for r in matching),
                                   row["final_exposure"] * row["incremental_deviance"])
