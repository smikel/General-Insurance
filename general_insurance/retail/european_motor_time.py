"""Pinned public European motor No Card frequency, chronological holdout."""
import argparse
import hashlib
from importlib.metadata import version
from pathlib import Path
import warnings

import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import PoissonRegressor
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from threadpoolctl import threadpool_limits

from general_insurance.pricing_lab.adapters import fit_estimator
from .cli import json_bytes
from .european_motor_monitor import freeze, markdown, monitor
from .model import bootstrap_delta, checked_predictions, metric, per_row_deviance


REVISION = "a609b07b3a72acde087e2aba54544f5ad30fbb79"
URL = f"https://raw.githubusercontent.com/dutangc/CASdatasets/{REVISION}/data/euMTPL.rda"
SIZE = 17829164
SHA = "cf3594f20c0c108fce8efba167f468697a9233372286b29eb81aa43aa724d195"
YEARS = (7, 8, 9)
ROWS = {7: 788932, 8: 789367, 9: 794898}
NUMERIC = ["age", "horsepower"]
CATEGORIES = ["fuel_type", "vehicle_category", "vehicle_use", "age_band"]
AGE_EDGES = (25, 35, 50, 65)
AGE_BANDS = ("under 25", "25–34", "35–49", "50–64", "65+")
REPEATS = 160
BASE = "poisson_glm"
TARGET = "no_card_claim_count_per_exposure"


def read_original(path):
    try:
        import pyreadr
    except ImportError as exc:
        raise ValueError("Install general_insurance/retail/requirements-european-motor.txt for RDA support") from exc
    with path.open("rb") as file:
        raw = file.read(SIZE+1)
    if len(raw) != SIZE or hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError("File is not the pinned original euMTPL.rda")
    d = pyreadr.read_r(str(path))
    if set(d) != {"euMTPL"}:
        raise ValueError("Expected one euMTPL data object")
    return d["euMTPL"]


def chronological(frame, strict=False):
    needed = {"year", "policy_id", "exposure", "num_nc", "cost_nc", "group", *NUMERIC, *CATEGORIES[:-1]}
    if needed - set(frame.columns):
        raise ValueError("Missing expected European motor data roles")
    if frame.policy_id.isna().any() or not frame.policy_id.is_unique:
        raise ValueError("Pinned chronological protocol requires unique policy keys across the three years")
    if set(frame.year) != set(YEARS):
        raise ValueError("Expected three original ordered calendar labels 7, 8, 9")
    if strict and (len(frame.columns) != 19 or frame.year.value_counts().to_dict() != ROWS):
        raise ValueError("Original release cohort census differs")
    _w = frame.exposure.to_numpy()
    _n = frame.num_nc.to_numpy()
    if (not np.isfinite(_w).all() or (_w <= 0).any() or (_w > 1).any()
            or not np.isfinite(_n).all() or (_n < 0).any() or (_n % 1 != 0).any()):
        raise ValueError("Exposure must be positive and at most one year; target counts must be nonnegative integers")
    if frame[NUMERIC + CATEGORIES[:-1]].isna().any().any() or not np.isfinite(frame[NUMERIC]).all().all():
        raise ValueError("Unexpected invalid input rating factor")
    cohorts = tuple(frame.loc[frame.year.eq(y)].copy() for y in YEARS)
    for d in cohorts:
        d["age_band"] = np.asarray(AGE_BANDS)[np.searchsorted(AGE_EDGES, d.age, side="right")]
    return cohorts


def target(frame):
    e = frame.exposure.to_numpy()
    return frame.num_nc.to_numpy()/e, e


def score(name, stage, a, p, w):
    return {"stage": stage, **metric(TARGET, name, a, p, w, 1)}


def describe_year(frame, split):
    exposure = float(frame.exposure.sum())
    count = int(frame.num_nc.sum())
    return {"split": split, "source_calendar_label": int(frame.year.iloc[0]), "policies": len(frame),
            "positive_count_policies": int(frame.num_nc.gt(0).sum()), "exposure": exposure, "count": count,
            "annualized_claim_count_rate": count/exposure,
            "ordered_policy_group_sha256": hashlib.sha256(np.asarray(frame.policy_id, dtype=">u8").tobytes()).hexdigest(),
            "negative_cost_rows_not_excluded_from_count": int(frame.cost_nc.lt(0).sum()),
            "source_group_counts_not_used": {str(k): int(v) for k, v in frame.group.value_counts().sort_index().items()}}


def benchmark(frame, strict=False, persistence=None):
    if persistence is not None and not 0 <= persistence <= 1:
        raise ValueError("Persistence must be a fraction from 0 to 1")
    tr, va, te = chronological(frame, strict=strict)
    a, w = target(tr)
    b, wv = target(va)
    features = ColumnTransformer([
        ("numeric", StandardScaler(), NUMERIC),
        ("category", OneHotEncoder(handle_unknown="ignore"), CATEGORIES),
    ], sparse_threshold=1.)
    X = features.fit_transform(tr)
    V = features.transform(va)
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        glm = PoissonRegressor(alpha=.001, solver="lbfgs", max_iter=400, tol=1e-7).fit(X, a, sample_weight=w)
    params = {"max_iter": 80, "max_leaf_nodes": 15, "learning_rate": .06}
    gbm = fit_estimator("gbm", "frequency", X, a, w, params)
    mean = float(np.average(a, weights=w))
    predictors = {"constant": lambda x: np.full(x.shape[0], mean), BASE: glm.predict, "poisson_histogram_gbm": gbm.predict}
    scores, predicted, scale, val = [], {}, {}, {}
    plans = {}
    # Freeze development scaling, optional drift assumptions and selection before final scoring.
    for name, model in predictors.items():
        v = checked_predictions(model(V))
        v_scale = float(np.dot(b, wv) / np.dot(v, wv))
        if not 0 < v_scale < np.inf:
            raise ValueError("Positive finite development scaling factor required")
        scale[name] = v_scale
        if persistence is not None:
            train_ae = float(np.dot(a, w) / np.dot(checked_predictions(model(X)), w))
            plans[name] = freeze(train_ae, v_scale, persistence)
        scores.append(score(name, "development_unscaled", b, v, wv))
        tuned = score(name, "development_scaled", b, v*scale[name], wv)
        scores.append(tuned)
        val[name] = tuned["deviance"]
    selected = min(val, key=lambda k: (val[k], k))
    del X, V

    F = features.transform(te)
    c, wf = target(te)
    for name, model in predictors.items():
        p = checked_predictions(model(F))
        predicted[name] = checked_predictions(p*scale[name])
        scores.append(score(name, "final_unscaled", c, p, wf))
        scores.append(score(name, "final_scaled", c, predicted[name], wf))
    scores += [score("constant", "training_unscaled", a, np.full(len(a), mean), w)]
    diff = []
    base = per_row_deviance(c, predicted[BASE], 1)
    for name, p in predicted.items():
        if name == BASE:
            continue
        improvement = base - per_row_deviance(c, p, 1)
        lo, hi = bootstrap_delta(improvement, wf, seed=20261215, repeats=REPEATS)
        diff.append({"model": name, "reference": BASE, "absolute_gain": float(np.average(improvement, weights=wf)),
                     "relative_gain": float(np.average(improvement, weights=wf)/np.average(base, weights=wf)),
                     "conditional_95pct_lo": lo, "conditional_95pct_hi": hi})
    bands = te.age_band.to_numpy()
    slices = []
    for label in AGE_BANDS:
        ix = bands == label
        measured = wf[ix].sum()
        n = int(te.num_nc.to_numpy()[ix].sum())
        if measured >= 100 and n >= 20:
            for k in dict.fromkeys((BASE, selected)):
                slices.append({"age_band": label, **score(k, "final_scaled", c[ix], predicted[k][ix], wf[ix])})

    report = {"kind": "public EU motor single-claim-type retrospective time holdout",
            "target": "num_nc, documented No Card counted claims per year of recorded policy exposure",
            "source": {"project": "CASdatasets", "revision": REVISION, "official_download": URL, "sha256": SHA},
            "cohorts": [describe_year(d, n) for n,d in zip(("train", "development", "final"), (tr, va, te))],
            "feature_contract": {"numeric": NUMERIC, "other": CATEGORIES, "age_band_edges": AGE_EDGES,
                                 "omitted": ["policy_id", "year", "group", "province", "gender", "all claims and costs"]},
            "model_contracts": {"constant": {"basis": "training count / training exposure"},
                                BASE: {"training_loss": "Poisson", "alpha": .001},
                                "poisson_histogram_gbm": gbm.training_contract},
            "development_calibration": scale, "selected_on_development": selected,
            "selection_rule": "lowest exposure-weighted Poisson deviance after development-only global calibration",
            "metrics": scores, "final_matched_scaled_comparison": diff, "final_credible_age_bands": slices,
            "limitations": [
                "Anonymized calendar labels 7→8→9 in the source; no Gregorian years are inferred.",
                "Calendar ordering is genuine but count valuation vintage/maturity, renewal, household and driver links are not available.",
                "No Card is one count type; the benchmark is not all-claims personal motor or a live quote test.",
                "Negative costs remain in the source and policies stay in count fitting. There is no loss or severity model here.",
                f"Intervals are {REPEATS} paired policy resamples, conditional on fixed models from one held-out year; no calendar/model-selection uncertainty.",
                "No Kaggle scores, causal direction, inflation, or inference to a current national market.",
            ]}
    if plans:
        report["monitoring"] = monitor((tr, va, te), selected, plans, predicted)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="local original CASdatasets euMTPL.rda")
    parser.add_argument("--out", type=Path, help="write aggregate JSON to a new file; default stdout")
    parser.add_argument("--monitor-report", type=Path, help="also write an exploratory drift review to a new Markdown file")
    parser.add_argument("--persistence", type=float, help="log-drift weight from 0 to 1 with --monitor-report (default: 0.5)")
    args = parser.parse_args(argv)
    if any(path and not path.parent.is_dir() for path in (args.out, args.monitor_report)):
        parser.error("Create the output directory first")
    if args.monitor_report:
        if args.monitor_report.exists() or (args.out and args.out.resolve() == args.monitor_report.resolve()):
            parser.error("Monitoring report must be a separate new file")
        if args.persistence is None:
            args.persistence = .5
        if not 0 <= args.persistence <= 1:
            parser.error("Persistence must be a fraction from 0 to 1")
    elif args.persistence is not None:
        parser.error("Use --persistence with --monitor-report")
    if args.out and args.out.exists():
        parser.error("Output must be a new file")
    try:
        d = read_original(args.input)
        with threadpool_limits(limits=1):
            out = benchmark(d, strict=True, persistence=args.persistence)
        out["runtime"] = {k: version(k) for k in ("pyreadr", "scikit-learn", "numpy", "pandas")}
        result = json_bytes(out)
        if args.monitor_report:
            with args.monitor_report.open("xb") as destination:
                destination.write(markdown(out).encode("utf-8"))
        if args.out:
            with args.out.open("xb") as destination:
                destination.write(result)
        else:
            print(result.decode("utf-8"), end="")
    except (ValueError, OSError, ConvergenceWarning) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
