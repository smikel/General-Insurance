"""Reusable modelling and audit workflow shared by notebook and CLI."""
from copy import deepcopy
from dataclasses import asdict
import hashlib
import importlib.util
import json
import warnings

import numpy as np
import pandas as pd
from scipy import sparse
import sklearn
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import GammaRegressor, PoissonRegressor, TweedieRegressor
from sklearn.metrics import mean_tweedie_deviance
from threadpoolctl import threadpool_limits

from .data import Config, load, numeric_field, partitions, target
from .features import Features


def serial_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


class Constant:
    def __init__(self, y, weight):
        self.rate = float(np.average(y, weights=weight))
        if self.rate <= 0:
            raise ValueError("No positive training outcome to estimate a log-link rate")

    def predict(self, X):
        return np.full(X.shape[0], self.rate)


EXTENSIONS = {}


def register_estimator(name, fit, objectives):
    """Register an explicitly weighted fit function; it must return predict(X)."""
    objective_names = set(objectives)
    if not name or name in {"constant", "glm", "gbm", "gam", "nn", "ebm", "xgboost"} or name in EXTENSIONS:
        raise ValueError("Use a new estimator name")
    if not callable(fit) or not objective_names or objective_names - {"frequency", "severity", "pure_premium"}:
        raise ValueError("Supply a callable and explicit supported objectives")
    EXTENSIONS[name] = (fit, objective_names)


def _fit(name, cfg, X, y, weight, settings):
    params = deepcopy(settings)
    if name == "constant":
        if params:
            raise ValueError("constant takes no parameters")
        return Constant(y, weight)
    if name == "glm":
        params = {"alpha": .001, "max_iter": 1000, **params}
        if {"power", "link", "fit_intercept"} & params.keys():
            raise ValueError("GLM objective, log-link and intercept are set by the lab")
        model_class = {"frequency": PoissonRegressor, "severity": GammaRegressor,
                       "pure_premium": TweedieRegressor}[cfg.objective]
        if cfg.objective == "pure_premium":
            params.update(power=cfg.tweedie_power, link="log")
        model = model_class(**params)
        with warnings.catch_warnings():
            warnings.simplefilter("error", ConvergenceWarning)
            return model.fit(X, y, sample_weight=weight)
    if name in EXTENSIONS:
        fitter, valid = EXTENSIONS[name]
        if cfg.objective not in valid:
            raise ValueError(f"{name} does not support {cfg.objective}")
        model = fitter(cfg.objective, X, y, weight, params)
        if not hasattr(model, "predict"):
            raise TypeError("Registered estimator fit did not return predict(X)")
        return model
    if importlib.util.find_spec("general_insurance.pricing_lab.adapters"):
        from .adapters import fit_estimator
        if cfg.objective == "pure_premium":
            if "power" in params:
                raise ValueError("Set common tweedie_power at the top of Config, not on one candidate")
            params["power"] = cfg.tweedie_power
        return fit_estimator(name, cfg.objective, X, y, weight, params)
    raise ValueError(f"Unavailable model {name}; use constant/glm or install/register an adapter")


def _prediction(model, X):
    with threadpool_limits(limits=1):
        value = np.asarray(model.predict(X), dtype=float)
    if value.shape != (X.shape[0],) or not np.isfinite(value).all() or (value <= 0).any():
        raise ValueError("The model must return one finite positive prediction per row")
    return value


def _power(cfg):
    return {"frequency": 1.0, "severity": 2.0, "pure_premium": cfg.tweedie_power}[cfg.objective]


def weighted_correlation(x, y, weight):
    mask = np.isfinite(x) & np.isfinite(y)
    x, y, w = x[mask], y[mask], weight[mask]
    if len(x) < 2 or np.ptp(x) == 0 or np.ptp(y) == 0:
        return None
    x = x - np.average(x, weights=w)
    y = y - np.average(y, weights=w)
    den = np.sqrt(np.dot(w, x*x) * np.dot(w, y*y))
    return float(np.clip(np.dot(w, x*y)/den, -1, 1)) if den > 0 and np.isfinite(den) else None


def metrics(y, pred, w, cfg):
    observed, predicted = float(np.dot(y, w)), float(np.dot(pred, w))
    return {"policies_or_claim_rows": len(y), "weight": float(w.sum()),
            "observed_total": observed, "predicted_total": predicted, "actual_expected": observed / predicted,
            "mean_observed_rate": observed / float(w.sum()), "mean_expected_rate": predicted / float(w.sum()),
            "weighted_actual_prediction_correlation": weighted_correlation(y, pred, w),
            "weighted_deviance": float(mean_tweedie_deviance(y, pred, sample_weight=w, power=_power(cfg)))}


class PricingLab:
    def __init__(self, config: Config):
        self._cfg = deepcopy(config)
        self._data, self.source_sha = load(self._cfg)
        self._parts, self.split = partitions(self._data, self._cfg)
        self._fitted = {}
        self._test = None

    def _cohort(self, idx):
        d = self._data.iloc[idx]
        y, w, eligible = target(d, self._cfg)
        if not eligible.any():
            raise ValueError("No eligible target rows in this partition")
        loc = np.flatnonzero(eligible)
        return d.iloc[loc], y[loc], w[loc]

    @property
    def selected(self):
        return self._selected

    @property
    def freeze_id(self):
        return self._freeze_id

    def _profile_segments(self, data, y, w):
        rows = []
        for name in self._features.spec:
            labels = self._features.labels(data, name)
            suppressed = np.zeros(len(data), dtype=bool)
            for level in np.unique(labels):
                mask = labels == level
                n, credibility = int(mask.sum()), float(w[mask].sum())
                if n < 5 or credibility < self._cfg.min_segment_weight:
                    suppressed |= mask
                    continue
                rows.append({"feature": name, "segment": str(level), "rows": n, "weight": credibility,
                             "weighted_observed_rate": float(np.average(y[mask], weights=w[mask]))})
            if suppressed.any():
                rows.append({"feature": name, "segment": "suppressed low-support levels (aggregate)",
                             "rows": int(suppressed.sum()), "weight": float(w[suppressed].sum())})
        return rows

    def prepare(self):
        if hasattr(self, "_features"):
            return deepcopy(self.profile)
        train, y, w = self._cohort(self._parts[0])
        self._features = Features(self._cfg).fit(train, w)
        values = {name: numeric_field(train, name) for name in self._cfg.numeric}
        correlations = [{"feature": left, "other_feature": right, "correlation": weighted_correlation(x, z, w)}
                        for i, (left, x) in enumerate(values.items()) for right, z in list(values.items())[i+1:]]
        contributions = y*w
        total = float(contributions.sum())
        k = max(1, int(np.ceil(0.01*len(contributions))))
        self.profile = {"training_rows": len(train), "excluded_training_rows": len(self._parts[0])-len(train),
                        "training_weight": float(w.sum()), "positive_training_rows": int(np.sum(y > 0)),
                        "observed_training_total": total,
                        "top_1pct_training_outcome_share": float(np.partition(contributions, -k)[-k:].sum() / total) if total else None,
                        "effective_training_rows_by_weight": float(w.sum()**2/np.dot(w, w)),
                        "observed_training_rate": float(np.average(y, weights=w)),
                        "training_duplicate_predictor_rows": int(train[[*self._cfg.numeric, *self._cfg.categorical]].duplicated().sum()),
                        "feature_profiles": self._features.profiles,
                        "training_segments": self._profile_segments(train, y, w),
                        "training_numeric_correlations": correlations,
                        "feature_transforms": self._features.manifest()}
        return deepcopy(self.profile)

    def fit(self):
        if self._fitted:
            raise ValueError("Candidates already fit in this session; use a new session for a new configuration")
        self.prepare()
        if self.profile["observed_training_rate"] <= 0:
            raise ValueError("No positive training outcome for this log-link pricing objective")
        train, y, weight = self._cohort(self._parts[0])
        val, vy, vw = self._cohort(self._parts[1])
        self._val = (val, vy, vw, self._features.transform(val))
        X, V = self._features.transform(train), self._val[3]
        rows = []
        for name, params in self._cfg.models.items():
            try:
                with threadpool_limits(limits=1):
                    fitted = _fit(name, self._cfg, X, y, weight, params)
                    scores = metrics(vy, _prediction(fitted, V), vw, self._cfg)
                contract = getattr(fitted, "training_contract", None)
                if contract is not None:
                    serial_hash(contract)
                self._fitted[name] = fitted
                rows.append({"model": name, "state": "scored", "parameters": deepcopy(params),
                             "training_contract": deepcopy(contract), **scores})
            except (ValueError, TypeError, ImportError, ConvergenceWarning) as exc:
                rows.append({"model": name, "state": "not scored", "reason": str(exc), "parameters": deepcopy(params)})
        self.candidates = rows
        if not self._fitted:
            raise ValueError("Every candidate was rejected: " + "; ".join(f"{r['model']}: {r['reason']}" for r in rows))
        best = min((r for r in rows if r["state"] == "scored"),
                   key=lambda row: (row["weighted_deviance"], {"constant": 0, "glm": 1}.get(row["model"], 2),
                                    row["model"]))
        if self._cfg.selection_model and self._cfg.selection_model not in self._fitted:
            raise ValueError("The manually selected candidate did not pass validation scoring")
        self._selected = self._cfg.selection_model or best["model"]
        self._selection_rule = ("reviewed choice after common validation" if self._cfg.selection_model else
                                "lowest weighted deviance on common validation")
        self._settings = asdict(self._cfg)
        self._settings.pop("path")
        self._runtime = {"numpy": np.__version__, "pandas": pd.__version__, "sklearn": sklearn.__version__}
        rates = _prediction(self._fitted[self.selected], V)
        # Chained notebooks may start BLAS with a different thread environment.
        # Hash rounded effective predictions, rather than irrelevant last bits.
        quantized = np.round(rates / self.profile["observed_training_rate"], 8)
        self._validation_digest = hashlib.sha256(quantized.astype(">f8").tobytes()).hexdigest()
        self._freeze_id = serial_hash({"source": self.source_sha, "split": self.split["partition_sha256"],
                                      "config": self._settings, "selected": self.selected,
                                      "runtime": self._runtime, "fit": self._validation_digest})
        return deepcopy(rows)

    def _scored_model(self, name=None):
        if not self._fitted:
            raise ValueError("Fit and compare on validation before scoring or auditing")
        label = name or self.selected
        if label not in self._fitted:
            raise ValueError("Select an available, successfully validated candidate")
        return self._fitted[label]

    def _segments(self, data, y, w, prediction):
        rows = []
        fields = self._cfg.segments or (*self._cfg.categorical, *self._cfg.numeric)
        for name in fields:
            values = self._features.labels(data, name)
            for label in np.unique(values):
                selected = values == label
                if w[selected].sum() < self._cfg.min_segment_weight or int(selected.sum()) < 5:
                    continue
                rows.append({"feature": name, "segment": str(label),
                             **metrics(y[selected], prediction[selected], w[selected], self._cfg)})
            low = [label for label in np.unique(values) if w[values == label].sum() < self._cfg.min_segment_weight
                   or int(np.sum(values == label)) < 5]
            selected = np.isin(values, low)
            if selected.any():
                rows.append({"feature": name, "segment": "suppressed low-support levels (aggregate)",
                             "policies_or_claim_rows": int(selected.sum()), "weight": float(w[selected].sum())})
        return rows

    def validation_segments(self):
        model = self._scored_model()
        d, y, w, X = self._val
        return self._segments(d, y, w, _prediction(model, X))

    def rating_curve(self, feature, max_points=30):
        """One-dimensional averaged model effect over reference training profiles."""
        model = self._scored_model()
        if feature not in self._cfg.numeric or not 2 <= max_points <= 100:
            raise ValueError("Choose a configured numeric feature and 2–100 curve points")
        train, _, w = self._cohort(self._parts[0])
        raw = numeric_field(train, feature)
        limits = np.quantile(raw[np.isfinite(raw)], [.05, .95])
        # Fixed training reference sample, not an observed or causal
        # contrast. It never reads final holdout.
        n = min(len(train), 1024)
        ix = np.random.default_rng(self._cfg.seed + 29).choice(len(train), size=n, replace=False)
        reference = train.iloc[ix].copy()
        rows = []
        for value in np.unique(np.linspace(*limits, max_points)):
            counterfactual = reference.assign(**{feature: value})
            predicted = _prediction(model, self._features.transform(counterfactual))
            rows.append({"feature_value": float(value), "mean_fitted_rate": float(np.average(predicted, weights=w[ix]))})
        return {"feature": feature, "reference_training_profiles": n, "rows": rows,
                "method": "Weighted fixed training profiles with one feature varied; not a causal effect."}

    def driver_stability(self):
        """Grouped encoded-feature permutation over two validation subsets."""
        model = self._scored_model()
        d, y, w, X = self._val
        if self._cfg.date:
            dates = pd.to_datetime(d[self._cfg.date].astype(str), format=self._cfg.date_format)
            distinct = pd.Index(dates.unique()).sort_values()
            if len(distinct) < 2:
                return {"method": "requires at least two distinct validation dates", "rows": []}
            first = (dates < distinct[len(distinct)//2]).to_numpy()
            folds = (np.flatnonzero(first), np.flatnonzero(~first))
            mode = "earlier and later validation dates"
        else:
            rand = np.random.default_rng(self._cfg.seed + 11).permutation(len(d))
            folds = np.array_split(rand, 2)
            mode = "random validation halves, not temporal"
        output = {"method": f"Grouped feature-column permutation, {mode}; correlated features share signal. Not causal.", "rows": []}
        for half, idx in enumerate(folds, start=1):
            if len(idx) < 10:
                continue
            subset = X[idx]
            base = metrics(y[idx], _prediction(model, subset), w[idx], self._cfg)["weighted_deviance"]
            perm = np.random.default_rng(self._cfg.seed + half).permutation(len(idx))
            for feature, sl in self._features.slices.items():
                candidate = sparse.hstack([subset[:, :sl.start], subset[perm, sl], subset[:, sl.stop:]], format="csr")
                changed = metrics(y[idx], _prediction(model, candidate), w[idx], self._cfg)["weighted_deviance"]
                output["rows"].append({"validation_half": half, "feature": feature, "rows": len(idx),
                                       "weight": float(w[idx].sum()), "increase_in_weighted_deviance": changed-base})
        for half in (1, 2):
            ordered = sorted((r for r in output["rows"] if r["validation_half"] == half),
                             key=lambda r: (-r["increase_in_weighted_deviance"], r["feature"]))
            for rank, row in enumerate(ordered, 1):
                row["rank_in_half"] = rank
        return output

    def judgement_bridge(self, adjustments):
        """Compare approved overlays only; never affect candidate fitting or holdout."""
        model = self._scored_model()
        d, y, w, X = self._val
        raw = _prediction(model, X)
        factor = np.ones(len(d))
        occupied = np.zeros(len(d), dtype=bool)
        receipts = []
        for row in adjustments:
            name, level = row["feature"], row["segment"]
            if name not in self._features.spec or not row.get("reference") or not row.get("reason"):
                raise ValueError("Each adjustment requires configured feature, segment, reference and reason")
            change = float(row["multiplier"])
            if not np.isfinite(change) or change <= 0:
                raise ValueError("Judgement multiplier must be finite and positive")
            match = self._features.labels(d, name) == level
            if (occupied & match).any() or not match.any():
                raise ValueError("An adjustment overlaps another adjustment or has no validation support")
            occupied |= match
            factor[match] = change
            receipts.append({"feature": name, "segment": level, "multiplier": change,
                             "reference": row["reference"], "reason": row["reason"],
                             "rows": int(match.sum()), "weight": float(w[match].sum())})
        changed = raw*factor
        if not np.isfinite(changed).all():
            raise ValueError("Judgement scenario overflowed")
        return {"basis": "validation only; separate from fitted technical model", "adjustments": receipts,
                "technical": metrics(y, raw, w, self._cfg), "adjusted": metrics(y, changed, w, self._cfg)}

    def open_test(self, freeze_id):
        model = self._scored_model()
        if not freeze_id or freeze_id != self.freeze_id:
            raise ValueError("Test is sealed. Copy the exact selected-fit freeze ID from validation")
        if self._test is None:
            d, y, w = self._cohort(self._parts[2])
            p = _prediction(model, self._features.transform(d))
            self._test = {"freeze_id": self.freeze_id, "model": self.selected,
                          "excluded_test_rows": len(self._parts[2])-len(d),
                          "metrics": metrics(y, p, w, self._cfg), "segments": self._segments(d, y, w, p)}
        return deepcopy(self._test)

    def report(self):
        self._scored_model()
        return deepcopy({"source_sha256": self.source_sha, "objective": self._cfg.objective, "score_power": _power(self._cfg),
                         "configuration": self._settings,
                         "runtime": self._runtime,
                         "approval_prediction_fingerprint": {"sha256": self._validation_digest,
                            "basis": "ordered validation predictions divided by training mean, rounded to 8 decimals"},
                         "selection_rule": self._selection_rule,
                         "selection_reason": self._cfg.selection_reason,
                         "split": self.split, "training": self.profile, "validation": self.candidates,
                         "selected_model": self.selected, "freeze_id": self.freeze_id,
                         "test_state": "released" if self._test else "sealed", "test": self._test})
