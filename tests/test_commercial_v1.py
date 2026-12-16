import contextlib
import csv
import hashlib
import io
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from general_insurance.commercial import __main__ as commercial


def record(key="severity_trend", value="1.1", unit="factor", **changes):
    obj = {
        "parameter": key, "scope": "illustrative-liability", "value": value, "unit": unit,
        "effective_date": "2026-01-01", "available_as_of": "2025-12-31", "expiry": "2026-12-31",
        "rationale": "Scenario for higher severity", "evidence": "Synthetic scenario reference",
        "approver_role": "pricing_actuary", "status": "approved",
    }
    obj.update(changes)
    return obj


class CommercialTests(unittest.TestCase):
    def setUp(self):
        self.data = deepcopy(commercial.EXAMPLE)

    def test_worked_case(self):
        result = commercial.run(self.data)
        self.assertEqual(result["raw"], {"exposure_loss": 1_250_000, "experience_loss": 1_000_000,
                                         "exposure_premium": 1_687_500, "experience_premium": 1_375_000})
        self.assertIsNone(result["selected"]["blend_loss"])
        self.assertEqual(result["checks"]["reported_occurrences"], 2)
        self.assertEqual(result["checks"]["raw_reported_ground_up_total"], 3_200_000)

    def test_payout_and_primary_cap(self):
        self.assertEqual(commercial.layer(101, 100, 100, 50), 0)
        self.assertEqual(commercial.layer(100, 400, 100, 50), 0)
        self.assertEqual(commercial.layer(140, 120, 100, 50), 20)
        self.assertEqual(commercial.layer(180, 400, 100, 50), 50)
        for loss in (0, 100, 120, 150, 180, 210, 400):
            first = commercial.layer(loss, 170, 100, 50)
            second = commercial.layer(loss, 170, 150, 50)
            self.assertEqual(commercial.layer(loss, 170, 100, 100), first + second)

    def test_case_trend_applies_before_layer_and_does_not_change_exposure_model(self):
        self.data["cases"] = [dict(self.data["cases"][0], case_incurred=950_000)]
        self.data["case_factor"] = 1
        result = commercial.run(self.data, [record()])
        self.assertEqual(result["raw"]["experience_loss"], 0)
        self.assertAlmostEqual(result["selected_strata"][1]["trended_layer"], 45_000)
        self.assertAlmostEqual(result["selected"]["experience_loss"], 22_500)
        self.assertEqual(result["bridge"][0]["delta_exposure_loss"], 0)
        self.assertAlmostEqual(result["bridge"][0]["delta_experience_premium"], 28_125)

    def test_development_and_reporting_completeness_are_not_the_same(self):
        self.data["cases"] = [dict(self.data["cases"][0], case_incurred=950_000)]
        self.data["case_factor"] = 1.1
        self.data["report_fraction"] = .75
        result = commercial.run(self.data)
        self.assertAlmostEqual(result["raw"]["experience_loss"], 30_000)
        self.assertAlmostEqual(result["raw_strata"][1]["developed_layer"], 45_000)

    def test_higher_limit_without_history_suppresses_experience_not_exposure(self):
        self.data["exposures"].append({"primary_limit": 3_000_000, "prospective": 100, "historical": 0})
        result = commercial.run(self.data)
        self.assertIsNone(result["raw"]["experience_loss"])
        self.assertGreater(result["raw"]["exposure_loss"], 1_250_000)
        self.assertEqual(result["checks"]["unmatched_attaching_strata"], 1)
        with self.assertRaisesRegex(ValueError, "positive credibility"):
            commercial.run(self.data, [record("credibility_weight", ".3", "fraction")])

    def test_limit_mix_change_keeps_frequency_severity_fixed(self):
        self.data["exposures"][0]["prospective"] = 500
        self.data["exposures"][1]["prospective"] = 500
        result = commercial.run(self.data)
        self.assertEqual(result["raw"]["exposure_loss"], 2_500_000)
        self.assertEqual(result["raw"]["experience_loss"], 2_000_000)

    def test_zero_reported_occurrences_flagged_distinct_from_missing(self):
        self.data["cases"] = []
        result = commercial.run(self.data)
        self.assertEqual(result["raw"]["experience_loss"], 0)
        self.assertEqual(result["checks"]["zero_reported_attaching_strata"], 1)
        self.assertEqual(result["checks"]["unmatched_attaching_strata"], 0)

    def test_invalid_terms_and_expenses(self):
        for terms in ({"annual_aggregate": 2_000_000}, {"primary_deductible": 1000}, {"share": .5}):
            value = deepcopy(self.data)
            value["terms"].update(terms)
            with self.assertRaisesRegex(ValueError, "unsupported"):
                commercial.run(value)
        with self.assertRaisesRegex(ValueError, "below one"):
            commercial.run(dict(self.data, profit_fraction=.8))
        with self.assertRaisesRegex(ValueError, "outside"):
            commercial.run(dict(self.data, width=0))
        with self.assertRaisesRegex(ValueError, "unsupported coverage"):
            commercial.run(dict(self.data, basis="claims-made"))

    def test_bad_case_census_duplicates_mixed_currency_and_leakage(self):
        with self.assertRaisesRegex(ValueError, "complete"):
            commercial.run(dict(self.data, complete_case_census=False))
        with self.assertRaisesRegex(ValueError, "duplicate occurrence"):
            commercial.run(dict(self.data, cases=self.data["cases"] + self.data["cases"][:1]))
        case = dict(self.data["cases"][0], currency="USD")
        with self.assertRaisesRegex(ValueError, "unknown fields"):
            commercial.run(dict(self.data, cases=[case]))
        case = dict(self.data["cases"][0], available_as_of="2026-01-01")
        with self.assertRaisesRegex(ValueError, "information cutoff"):
            commercial.run(dict(self.data, cases=[case]))

    def test_judgement_validation_and_reversibility(self):
        for bad in (record(scope="different"), record(unit="dollars"), record(expiry="2025-12-31"),
                    record(available_as_of="2026-01-01"), record(approver_role="unrecognised"),
                    record(value="NaN"), record(evidence="")):
            with self.subTest(record=bad), self.assertRaises(ValueError):
                commercial.run(self.data, [bad])
        with self.assertRaisesRegex(ValueError, "duplicate judgement"):
            commercial.run(self.data, [record(), record()])
        request = [record("frequency", ".05", "occurrences_per_risk_year"),
                   record("credibility_weight", ".25", "fraction")]
        adjusted = commercial.run(self.data, request)
        original = commercial.run(self.data)
        self.assertEqual(adjusted["raw"], original["raw"])
        self.assertEqual(adjusted["selected"]["blend_loss"], 1_421_875)
        self.assertEqual(adjusted["bridge"][-1]["blend_delta_vs_selected_exposure_loss"], -140_625)
        draft = commercial.run(self.data, [record(status="draft", approver_role="")])
        self.assertEqual(draft["raw"]["experience_loss"], draft["selected"]["experience_loss"])
        self.assertEqual(draft["judgement_review"][0]["applied"], "no")

    def test_audit_pack_bridge_hashes_and_excel_narrative(self):
        rows = [record(rationale="=2+2")]
        source = commercial.encoded(self.data).encode()
        raw_judgement = commercial.csv_text(rows, commercial.JUDGEMENT_FIELDS).encode()
        result = commercial.run(self.data, rows)
        pack = commercial.build_pack(result, self.data, source, raw_judgement)
        manifest = json.loads(pack["manifest.json"])
        self.assertEqual(manifest["source_sha256"], hashlib.sha256(source).hexdigest())
        self.assertEqual(manifest["judgement_sha256"], hashlib.sha256(raw_judgement).hexdigest())
        for name, digest in manifest["outputs_sha256"].items():
            self.assertEqual(digest, hashlib.sha256(pack[name].encode(
                "utf-8-sig" if name.endswith(".csv") else "utf-8")).hexdigest())
        self.assertNotIn("fixture-a", "".join(pack.values()))
        self.assertIn("'=2+2", pack["judgement_review.csv"])
        self.assertEqual(commercial.read_csv(pack["judgement_template.csv"].encode("utf-8-sig")), [])
        self.assertIn("judgement-only", pack["driver_evidence.csv"])
        drive = list(csv.DictReader(io.StringIO(pack["judgement_bridge.csv"])))
        self.assertTrue(drive[0]["delta_experience_premium"])

    def test_cli_prints_example(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(commercial.main(["--example", "--stdout"]), 0)
        self.assertEqual(json.loads(output.getvalue())["raw"]["exposure_loss"], 1_250_000)

    def test_cli_saves_pack_reruns_input_and_rejects_overwrite(self):
        try:
            folder = tempfile.TemporaryDirectory()
        except OSError:
            self.skipTest("no writable temporary directory in this executor")
        with folder as tmp:
            source, target = Path(tmp) / "example.json", Path(tmp) / "run"
            self.assertEqual(commercial.main(["--write-example", str(source)]), 0)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(commercial.main(["--input", str(source), "--out", str(target)]), 0)
            manifest = json.loads((target / "manifest.json").read_text())
            for name, digest in manifest["outputs_sha256"].items():
                self.assertEqual(hashlib.sha256((target / name).read_bytes()).hexdigest(), digest)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(commercial.main(["--input", str(source), "--out", str(target)]), 2)
            self.assertEqual(json.loads((target / "summary.json").read_text())["raw"]["experience_loss"], 1_000_000)


if __name__ == "__main__":
    unittest.main()
