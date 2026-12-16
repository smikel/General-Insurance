"""Contracts for the opt-in pricing lab estimators."""
import importlib.util
import unittest

import numpy as np
from scipy import sparse

from general_insurance.pricing_lab import adapters


def fixture(objective):
    v = np.linspace(-2, 2, 180)
    X = sparse.csr_matrix(np.column_stack([v, np.arange(len(v)) % 2]))
    y = np.exp(v) if objective == "severity" else np.maximum(v, 0.)
    return X, y, np.linspace(.1, 2., len(v))


class ModelAdapters(unittest.TestCase):
    def _exercise(self, name, config):
        for obj in adapters.OBJECTIVES:
            with self.subTest(model=name, objective=obj):
                X, y, weight = fixture(obj)
                params = config | ({"power": 1.7} if obj == "pure_premium" else {})
                model = adapters.fit_estimator(name, obj, X, y, weight, params)
                p = model.predict(X)
                self.assertEqual(p.shape, y.shape)
                self.assertTrue(np.all(np.isfinite(p) & (p > 0)))
                self.assertEqual(model.training_contract["sample_weight"],
                                 "claim_count" if obj == "severity" else "earned_exposure")
                self.assertFalse(model.training_contract["builtin_validation_split"])
                self.assertEqual(model.training_contract["evaluation_tweedie_power"],
                                 {"frequency": 1., "severity": 2., "pure_premium": 1.7}[obj])
                np.testing.assert_allclose(p, model.predict(X.toarray()))
                with self.assertRaisesRegex(ValueError, "feature count"):
                    model.predict(X[:, :1])

    def test_core_models_all_objectives(self):
        self._exercise("gam", {"n_knots": 4})
        self._exercise("gbm", {"max_iter": 5})
        self._exercise("nn", {"max_iter": 5, "hidden_units": 8})

    @unittest.skipUnless(importlib.util.find_spec("xgboost"), "xgboost optional")
    def test_xgboost_all_objectives(self):
        self._exercise("xgboost", {"n_estimators": 5})

    @unittest.skipUnless(importlib.util.find_spec("interpret"), "EBM optional")
    def test_ebm_all_objectives(self):
        self._exercise("ebm", {"max_rounds": 5})

    def test_prohibits_invalid_weights_targets_and_implicit_split(self):
        X, y, w = fixture("frequency")
        with self.assertRaisesRegex(ValueError, "positive"):
            adapters.fit_estimator("gbm", "frequency", X, y, w * 0, {})
        with self.assertRaisesRegex(ValueError, "positive"):
            adapters.fit_estimator("gbm", "severity", X, y, w, {})
        with self.assertRaisesRegex(ValueError, "Unsupported parameters"):
            adapters.fit_estimator("gbm", "frequency", X, y, w, {"early_stopping": True})
        with self.assertRaisesRegex(ValueError, "power"):
            adapters.fit_estimator("gbm", "frequency", X, y, w, {"power": 1.2})

    def test_weighted_loss_reaches_the_weighted_constant(self):
        X = sparse.csr_matrix(np.zeros((30, 1)))
        y = np.r_[np.ones(29), 8.]
        w = np.r_[np.ones(29), 40.]
        model = adapters.fit_estimator("gbm", "frequency", X, y, w, {"max_iter": 3})
        self.assertAlmostEqual(model.predict(X[:1])[0], np.average(y, weights=w))

    def test_gam_learns_additive_basis_not_test_knots(self):
        X, y, w = fixture("frequency")
        model = adapters.fit_estimator("gam", "frequency", X, y, w, {"n_knots": 4})
        self.assertEqual(model.training_contract["smoothed_encoded_columns"], [0])
        # Outside its training range, the spline does not extrapolate an explosive trend.
        low, lower = model.predict(sparse.csr_matrix([[-2., 0.], [-100., 0.]]))
        self.assertAlmostEqual(low, lower)

    def test_nn_uses_recorded_training_target_scale(self):
        X, y, w = fixture("severity")
        model = adapters.fit_estimator("nn", "severity", X, y, w, {"max_iter": 4, "hidden_units": 8})
        self.assertAlmostEqual(model.training_contract["target_scale"], np.average(y, weights=w))
        self.assertIn("poisson_quasi", model.training_contract["training_loss"])


if __name__ == "__main__":
    unittest.main()
