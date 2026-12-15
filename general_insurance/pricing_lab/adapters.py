"""Optional models for common annualized loss/claim targets and actuarial weights."""
from dataclasses import dataclass
from importlib import metadata
import warnings

import numpy as np
from scipy import sparse
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import GammaRegressor, PoissonRegressor, TweedieRegressor
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import SplineTransformer
from threadpoolctl import threadpool_limits


OBJECTIVES = ("frequency", "severity", "pure_premium")
MODELS = ("gam", "gbm", "xgboost", "ebm", "nn")
MAX_DENSE_BYTES = 512 * 1024**2
DEFAULT_PARAMS = {
    "gam": {"alpha": .001, "n_knots": 5, "max_iter": 600},
    "gbm": {"max_iter": 180, "learning_rate": .06, "max_leaf_nodes": 15,
            "min_samples_leaf": 30, "l2_regularization": 1., "random_state": 13},
    "xgboost": {"n_estimators": 180, "learning_rate": .06, "max_depth": 4,
                "min_child_weight": 20., "reg_lambda": 1., "random_state": 13},
    "ebm": {"max_rounds": 240, "learning_rate": .05, "max_bins": 64,
            "interactions": 0, "min_samples_leaf": 30, "random_state": 13},
    "nn": {"hidden_units": 32, "max_iter": 30, "learning_rate_init": .001,
           "alpha": .001, "batch_size": 1024, "random_state": 13},
}
LIMITS = {
    "alpha": (0., 1e4), "n_knots": (2, 10), "max_iter": (1, 4000),
    "learning_rate": (1e-6, 1.), "learning_rate_init": (1e-6, 1.),
    "max_leaf_nodes": (2, 255), "min_samples_leaf": (1, 1_000_000),
    "l2_regularization": (0., 1e6), "random_state": (0, 2147483647),
    "n_estimators": (1, 4000), "max_depth": (1, 12), "min_child_weight": (0., 1e6),
    "reg_lambda": (0., 1e6), "max_rounds": (1, 10_000), "max_bins": (8, 1024),
    "interactions": (0, 20), "hidden_units": (1, 256), "batch_size": (1, 8192),
}


def _parameters(name, objective, params):
    if name not in MODELS or objective not in OBJECTIVES:
        raise ValueError(f"Unsupported model/objective: {name}/{objective}")
    if not isinstance(params, dict):
        raise ValueError("Estimator params must be a dictionary")
    params = params.copy()
    if "power" in params and objective != "pure_premium":
        raise ValueError("Tweedie power is only for pure_premium")
    power = params.pop("power", 1.5)
    if type(power) not in (int, float) or not 1 < power < 2:
        raise ValueError("Tweedie power must be between 1 and 2")
    config = DEFAULT_PARAMS[name] | params
    if config.keys() - DEFAULT_PARAMS[name].keys():
        raise ValueError(f"Unsupported parameters for {name}: {sorted(config.keys() - DEFAULT_PARAMS[name].keys())}")
    for key, value in config.items():
        lo, hi = LIMITS[key]
        if (type(value) not in (int, float) or (type(lo) is int and type(value) is not int)
                or not lo <= value <= hi):
            raise ValueError(f"{key} must be in [{lo}, {hi}]")
    return config, float(power)


def _matrix(X, *, dense=False):
    if sparse.issparse(X):
        X = sparse.csr_matrix(X, dtype=np.float64)
        values = X.data
    else:
        X = np.asarray(X, dtype=np.float64)
        values = X
    if len(X.shape) != 2 or not all(X.shape) or not np.isfinite(values).all():
        raise ValueError("X must be a nonempty finite numeric matrix")
    if dense and sparse.issparse(X):
        if X.shape[0] * X.shape[1] * 8 > MAX_DENSE_BYTES:
            raise ValueError("Dense estimator input would exceed 512 MiB; use sparse GAM or NN, or reduce features")
        return X.toarray()  # Explicit zeros are numeric zeros, not sparse missing values.
    return X


def _targets(objective, y, w, size):
    y, w = np.asarray(y, dtype=float), np.asarray(w, dtype=float)
    if y.shape != (size,) or w.shape != (size,) or not np.isfinite(y).all() or not np.isfinite(w).all():
        raise ValueError("Targets and weights must be finite vectors matching X")
    if (w <= 0).any() or not np.isfinite(w.sum()):
        raise ValueError("All supplied sample weights must be positive with finite sum")
    if (y < 0).any() or not (y > 0).any() or (objective == "severity" and (y <= 0).any()):
        raise ValueError("Severity requires positive targets; other objectives require nonnegative targets with a positive observation")
    return y, w


def _matrix_column(X, column):
    if sparse.issparse(X):
        return X[:, column].toarray()
    return X[:, column:column+1]


class AdditiveBasis:
    """Replace continuous columns with cubic spline blocks; leave coarse indicators intact."""
    def __init__(self, n_knots):
        self.n_knots = n_knots

    def fit(self, X, weight):
        self.transforms = {}
        for j in range(X.shape[1]):
            x = _matrix_column(X, j)
            if np.unique(x).size <= max(7, self.n_knots):
                continue
            v = x[:, 0]
            order = np.argsort(v, kind="stable")
            vals, w = v[order], weight[order]
            knots = np.unique(np.interp(
                np.linspace(0, 1, self.n_knots),
                (np.cumsum(w) - w / 2) / w.sum(), vals,
            ))
            if len(knots) < 2:
                continue
            self.transforms[j] = SplineTransformer(
                knots=knots[:, None], degree=3, include_bias=False,
                extrapolation="constant", sparse_output=True,
            ).fit(x)
        if not self.transforms:
            raise ValueError("GAM needs at least one encoded numeric feature with more than seven observed levels")
        return self

    def transform(self, X):
        blocks = [
            self.transforms[j].transform(_matrix_column(X, j)) if j in self.transforms
            else sparse.csr_matrix(X[:, j:j+1])
            for j in range(X.shape[1])
        ]
        return sparse.hstack(blocks, format="csr")


@dataclass
class FittedEstimator:
    model: object
    columns: int
    dense: bool
    basis: object
    target_scale: float
    training_contract: dict

    def predict(self, X):
        X = _matrix(X, dense=self.dense)
        if X.shape[1] != self.columns:
            raise ValueError("Prediction feature count differs from training")
        if self.basis is not None:
            X = self.basis.transform(X)
        with threadpool_limits(limits=1):
            prediction = np.asarray(self.model.predict(X), dtype=float) * self.target_scale
        if (prediction.shape != (X.shape[0],) or not np.isfinite(prediction).all()
                or (prediction <= 0).any()):
            raise ValueError("Estimator did not return finite strictly positive predictions; no silent clipping")
        return prediction


def fit_estimator(name, objective, X_train, y_train, sample_weight, params):
    """Fit by weighted rates in input units; no implicit train/validation resplit."""
    config, power = _parameters(name, objective, params)
    dense = name in {"gbm", "xgboost", "ebm"}
    X = _matrix(X_train, dense=dense)
    columns = X.shape[1]
    y, w = _targets(objective, y_train, sample_weight, X.shape[0])
    basis, scale = None, 1.
    package, convergence = "scikit-learn", None
    if name == "gam":
        basis = AdditiveBasis(config["n_knots"]).fit(X, w)
        X = basis.transform(X)
        model_params = {k: config[k] for k in ("alpha", "max_iter")}
        kind = {"frequency": PoissonRegressor, "severity": GammaRegressor,
                "pure_premium": TweedieRegressor}[objective]
        if objective == "pure_premium":
            model_params.update(power=power, link="log")
        model = kind(**model_params)
        loss = {"frequency": "poisson", "severity": "gamma", "pure_premium": f"tweedie:{power}"}[objective]
    elif name == "gbm":
        training = "gamma" if objective == "severity" else "poisson"
        model = HistGradientBoostingRegressor(loss=training, early_stopping=False, **config)
        loss = "poisson_quasi_loss" if objective == "pure_premium" else training
    elif name == "xgboost":
        package = "xgboost-cpu"
        try:
            from xgboost import XGBRegressor
        except ImportError as exc:
            raise ValueError("xgboost requires optional requirements-adapters.txt") from exc
        loss = {"frequency": "count:poisson", "severity": "reg:gamma", "pure_premium": "reg:tweedie"}[objective]
        extra = {"tweedie_variance_power": power} if objective == "pure_premium" else {}
        model = XGBRegressor(objective=loss, tree_method="hist", n_jobs=1, verbosity=0, **config, **extra)
    elif name == "ebm":
        package = "interpret-core"
        try:
            from interpret.glassbox import ExplainableBoostingRegressor
        except ImportError as exc:
            raise ValueError("ebm requires optional requirements-adapters.txt") from exc
        loss = {"frequency": "poisson_deviance", "severity": "gamma_deviance",
                "pure_premium": f"tweedie_deviance:variance_power={power}"}[objective]
        model = ExplainableBoostingRegressor(
            objective=loss, validation_size=0, outer_bags=1, early_stopping_rounds=0,
            smoothing_rounds=0, interaction_smoothing_rounds=0, n_jobs=1, **config,
        )
    else:
        base = float(np.average(y, weights=w))
        if not np.isfinite(base) or base <= 0:
            raise ValueError("Cannot normalise the neural network target")
        y, scale = y / base, base
        choices = {k: v for k, v in config.items() if k != "hidden_units"}
        choices["batch_size"] = min(choices["batch_size"], len(y))
        model = MLPRegressor(
            loss="poisson", hidden_layer_sizes=(config["hidden_units"],),
            early_stopping=False, solver="adam", **choices,
        )
        loss = "poisson_quasi_loss_scaled_by_weighted_training_mean"
    with warnings.catch_warnings(record=True) as caught, threadpool_limits(limits=1):
        warnings.simplefilter("always", ConvergenceWarning)
        model.fit(X, y, sample_weight=w)
    # No rows or categoricals are copied into the audit.
    hit_budget = any(issubclass(x.category, ConvergenceWarning) for x in caught)
    if name == "gam" and hit_budget:
        raise ValueError("GAM solver did not converge; review basis, regularization, or iteration budget")
    try:
        version = metadata.version(package)
    except metadata.PackageNotFoundError:
        version = metadata.version("xgboost") if package == "xgboost-cpu" else "unknown"
    contract = {
        "estimator": name, "training_loss": loss, "evaluation_tweedie_power": (
            {"frequency": 1., "severity": 2.}.get(objective, power)
        ),
        "target": "average_positive_claim_severity" if objective == "severity" else "annualized_rate",
        "sample_weight": "claim_count" if objective == "severity" else "earned_exposure",
        "training_rows": len(y), "positive_predictions_required": True,
        "target_scale": float(scale), "builtin_validation_split": False,
        "parameters": config, "dense_numeric_zero_preserved": dense,
        "iteration_budget_warning": hit_budget, "library": package, "library_version": version,
    }
    if basis is not None:
        contract["additive_basis"] = "training-only weighted-quantile cubic B-splines; ridge penalty, not estimated smoothness"
        contract["smoothed_encoded_columns"] = sorted(basis.transforms)
    return FittedEstimator(model, columns, dense, basis, scale, contract)
