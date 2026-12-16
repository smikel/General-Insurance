import os
from pathlib import Path
import unittest

import numpy as np

from general_insurance.retail.data import FREQ, FREQ_COLUMNS, parse_arff, read_source
from general_insurance.retail.noll_frequency import (
    PAPER_SPLIT_COUNTS, paper_score, paper_split, r_mersenne_twister, reproduce,
)


class NollFrequencyTest(unittest.TestCase):
    def test_r_seed_and_sample_without_replacement(self):
        # R's classic set.seed(1); runif(1).
        raw = r_mersenne_twister(1).randint(2**32, dtype=np.uint32)
        self.assertAlmostEqual(int(raw) / 2**32, 0.2655086631421, places=13)
        training, test = paper_split(100)
        self.assertEqual((len(training), len(test)), (90, 10))
        self.assertEqual(sorted(np.concatenate([training, test])), list(range(100)))
        self.assertNotEqual(test.tolist(), paper_split(100, rejection=True)[1].tolist())

    def test_metric_policy_denominator_and_zero_count(self):
        self.assertEqual(paper_score(np.array([0, 2]), np.array([1.0, 2.0])), 100.0)

    @unittest.skipUnless(os.environ.get("GI_NOLL_FREQ_DATA_DIR"), "Pinned OpenML input not supplied")
    def test_real_published_holdout(self):
        directory = Path(os.environ["GI_NOLL_FREQ_DATA_DIR"])
        frame = parse_arff(read_source(directory, FREQ, download=False), FREQ_COLUMNS)
        report = reproduce(frame)
        self.assertTrue(all(report["checks"].values()))
        self.assertEqual(report["split"]["holdout"]["capped_claim_count_bins_0_to_4"], PAPER_SPLIT_COUNTS[1])
        self.assertAlmostEqual(report["scores"]["holdout"]["constant"], 33.861492, places=5)
        self.assertAlmostEqual(report["scores"]["holdout"]["poisson_glm"], 32.171234, places=5)
        self.assertEqual(report["split"]["holdout"]["ordered_policy_id_sha256"],
                         "3bebae4cbfdd942cca47ca716cd2a72279055b2b5a0e5d197cc18654a92f06a1")
        self.assertEqual(report["rounding_negative_control"]["ordered_policy_id_sha256"],
                         "5650e3d2b9914bd5278b12fab2e32059940e83bb6298a6aad23a766a7bc32b4f")


if __name__ == "__main__":
    unittest.main()
