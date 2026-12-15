import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from general_insurance import kaggle_porto as porto


class BinaryRankMetricTest(unittest.TestCase):
    def test_rank_direction_constant_and_mixed_tie(self):
        labels = {5: 1, 10: 0, 15: 1, 20: 0}
        self.assertEqual(porto.normalized_gini(labels, labels)["normalized_gini"], 1)
        reverse = {i: 1 - t for i, t in labels.items()}
        self.assertEqual(porto.normalized_gini(labels, reverse)["normalized_gini"], -1)
        constant = dict.fromkeys(labels, 0.4)
        self.assertEqual(porto.normalized_gini(labels, constant)["normalized_gini"], 0)
        result = porto.normalized_gini(labels, {20: 0.1, 15: 0.3, 10: 0.8, 5: 0.8})
        self.assertEqual(result["normalized_gini"], 0.25)
        self.assertEqual(result["mixed_class_tied_pair_fraction"], 0.25)
        self.assertEqual(result["tie_order_bounds"], [0.0, 0.5])

    def test_bad_alignment_and_degenerate_labels(self):
        with self.assertRaisesRegex(ValueError, "identical"):
            porto.normalized_gini({5: 0, 7: 1}, {5: 0.2, 6: 0.1})
        with self.assertRaisesRegex(ValueError, "each label"):
            porto.normalized_gini({5: 1, 7: 1}, {5: 0.9, 7: 0.3})


class BenchmarkFileTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.files = Path(self.temp.name)

    def write(self, name, value):
        f = self.files / name
        f.write_text(value, encoding="utf-8")
        return f

    def test_local_cli_joins_by_id_and_cannot_claim_leaderboard(self):
        targets = self.write("local.csv", "id,target\n5,1\n7,0\n")
        prediction = self.write("pred.csv", "id,target\n7,0.1\n5,0.9\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(porto.main(["score-local", "--labels", str(targets),
                                        "--predictions", str(prediction)]), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["normalized_gini"], 1)
        self.assertFalse(result["leaderboard_comparable"])
        self.assertEqual(len(result["inputs_sha256"]["predictions"]), 64)

    def test_probability_header_duplicates_and_missing_ids(self):
        truth = self.write("labels.csv", "id,target\n5,0\n7,1\n")
        for data, error in [
            ("id,target\n5,0.1\n5,0.9\n", "duplicate"),
            ("id,target\n5,0.1\n6,0.9\n", "1 missing, 1 extra"),
            ("id,target\n5,nan\n7,0.9\n", "finite"),
            ("id,target\n5,1.8\n7,0.9\n", "finite"),
            ("id,target\n05,0.1\n7,0.9\n", "invalid id"),
            ("id,target,other\n5,0.1,0\n7,0.9,1\n", "exact CSV header"),
        ]:
            with self.subTest(data=data):
                attempt = self.write("attempt.csv", data)
                with self.assertRaisesRegex(ValueError, error):
                    porto.score_local(truth, attempt)

    def test_submission_demands_full_test_shape_and_second_identity_file(self):
        header = "id," + ",".join(f"ps_ind_{i:02}" for i in range(57))
        feature_values = ",".join("0" for _ in range(57))
        data = self.write("test.csv", f"{header}\n7,{feature_values}\n5,{feature_values}\n")
        sample = self.write("sample.csv", "id,target\n7,0.5\n5,0.5\n")
        predicted = self.write("submission.csv", "id,target\n5,0.9\n7,0.1\n")
        with self.assertRaisesRegex(ValueError, r"expected the full 892816"):
            porto.check_submission(data, sample, predicted)
        with patch.object(porto, "TEST_ROWS", 2):
            result = porto.check_submission(data, sample, predicted)
            self.assertIsNone(result["normalized_gini"])
            self.assertFalse(result["leaderboard_comparable"])
            self.assertFalse(result["data_origin_verified_by_tool"])
            self.assertEqual(result["sample_rows"], 2)
            other = self.write("other.csv", "id,target\n7,0.5\n6,0.5\n")
            with self.assertRaisesRegex(ValueError, "sample submission.*1 missing, 1 extra"):
                porto.check_submission(data, other, predicted)
            with self.assertRaisesRegex(ValueError, "predictions.*1 missing, 1 extra"):
                porto.check_submission(data, sample, other)
        with self.assertRaisesRegex(ValueError, "without target"):
            porto.check_submission(sample, sample, predicted)


if __name__ == "__main__":
    unittest.main()
