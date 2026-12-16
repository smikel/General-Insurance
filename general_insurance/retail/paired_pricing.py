"""Matched French motor technical pure-premium benchmark, not a Kaggle score."""
import argparse
import warnings
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path

import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.exceptions import ConvergenceWarning
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.linear_model import TweedieRegressor
from threadpoolctl import threadpool_limits

from general_insurance.pricing_lab.adapters import fit_estimator
from .cli import json_bytes, sha, SPLIT_RULE
from .data import (CATEGORICAL, NUMERIC, FREQ, FREQ_COLUMNS, SEV, SEV_COLUMNS,
                   parse_arff, partitions, read_source, reconcile)
from .model import ALPHA, POWER, bootstrap_delta, checked_predictions, forecast_pair, metric, per_row_deviance


SEED = 20261215
BASELINE = "poisson_gamma"
REPEATS = 300


def calibration_factor(actual_rate, predicted_rate, exposure):
    """Make portfolio expected equal observed using one calibration cohort."""
    a = float(np.dot(actual_rate, exposure))
    e = float(np.dot(checked_predictions(predicted_rate), exposure))
    if not 0 < a < np.inf or not 0 < e < np.inf:
        raise ValueError("Positive finite development loss and prediction required for calibration")
    return a/e


def exposure_gini(actual_rate, predicted_rate, exposure):
    """Absolute exposure-Lorenz index; tied predictions form one group."""
    order = np.argsort(predicted_rate, kind="stable")
    dollars = np.asarray(actual_rate)[order] * exposure[order]
    if dollars.sum() <= 0:
        return None
    rates = predicted_rate[order]
    groups = np.r_[0, np.flatnonzero(rates[1:] != rates[:-1]) + 1]
    x = np.r_[0., np.cumsum(np.add.reduceat(exposure[order], groups)) / exposure.sum()]
    y = np.r_[0., np.cumsum(np.add.reduceat(dollars, groups)) / dollars.sum()]
    return float(1 - np.sum(np.diff(x) * (y[1:] + y[:-1])))


def _census(frame, split, status):
    return dict(split=split, cohort=status, policies=len(frame),
                recorded_positive_policies=int(frame.ClaimNb.gt(0).sum()),
                recorded_claim_count=int(frame.ClaimNb.sum()), exposure_years=float(frame.Exposure.sum()),
                policies_with_known_amount=int(frame.amount.notna().sum()),
                known_source_claim_amount=float(frame.amount.sum()) if frame.amount.notna().any() else None)


def _cohorts(joined):
    cuts = partitions(joined, SEED)
    retain = []
    audit = []
    tokens = []
    for name, cut in zip(("train", "development", "final"), cuts):
        paired = cut.loc[cut.loss_eligible].copy()
        if paired.empty or not paired.ClaimNb.gt(0).any():
            raise ValueError("Each matched cohort needs positive eligible claims")
        pos = paired.ClaimNb.gt(0)
        if ((paired.amount.gt(0) != pos).any() or paired.amount.isna().any()
                or not paired.loc[pos, "severity_rows"].eq(paired.loc[pos, "ClaimNb"]).all()
                or paired.loc[~pos, "severity_rows"].notna().any()):
            raise ValueError("Matched policy amount and claim counts do not reconcile")
        retain.append(paired)
        tokens.append({"split": name, "matched_ordered_policy_hash": sha(np.asarray(paired.IDpol, dtype=">u8").tobytes())})
        audit += [_census(cut, name, "broad_count"), _census(paired, name, "paired_cost")]
        audit += [_census(g, name, str(k)) for k, g in cut.loc[~cut.loss_eligible].groupby("match_status", sort=True)]
    return retain, audit, tokens


def _fits(train, development, final, include_xgboost):
    composed = forecast_pair(train, (development, final))
    models = {BASELINE: {
        "development": composed[0][2], "final": composed[1][2],
        "contract": {"frequency": "Poisson count rate; earned exposure weights",
                     "severity": "Gamma positive policy-average amount; claim count weights",
                     "composition": "rate times average severity", "alpha": ALPHA,
                     "features": "same input rating variables; severity transform learned on its positive training cohort"},
    }}
    weight = train.Exposure.to_numpy()
    y = train.amount.to_numpy() / weight
    constant = np.average(y, weights=weight)
    models["constant"] = {"development": np.full(len(development), constant),
                          "final": np.full(len(final), constant),
                          "contract": {"model": "training mean loss per exposure"}}
    transform = ColumnTransformer([
        ("continuous", StandardScaler(), list(NUMERIC)),
        ("encodings", OneHotEncoder(handle_unknown="ignore"), list(CATEGORICAL)),
    ], sparse_threshold=1.)
    X = transform.fit_transform(train)
    D, F = transform.transform(development), transform.transform(final)
    glm = TweedieRegressor(power=POWER, alpha=ALPHA, link="log", solver="lbfgs", max_iter=600, tol=1e-6)
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        glm.fit(X, y, sample_weight=weight)
    models["tweedie_glm"] = {"development": glm.predict(D), "final": glm.predict(F),
                             "contract": {"model": "direct Tweedie log-link", "alpha": ALPHA, "power": POWER}}
    candidates = {"gbm": {"max_iter": 100, "power": POWER}}
    if include_xgboost:
        candidates["xgboost"] = {"n_estimators": 100, "power": POWER}
    for name, settings in candidates.items():
        model = fit_estimator(name, "pure_premium", X, y, weight, settings)
        models[name] = {"development": model.predict(D), "final": model.predict(F), "contract": model.training_contract}
    return models, composed


def paired_comparison(joined, include_xgboost=False):
    (train, development, final), cohort, identities = _cohorts(joined)
    ew = development.Exposure.to_numpy()
    fw = final.Exposure.to_numpy()
    dy = development.amount.to_numpy()/ew
    models, pair = _fits(train, development, final, include_xgboost)

    def row(split, label, truth, pred, weight, state):
        return {"split": split, "calibration": state, "exposure_gini": exposure_gini(truth, pred, weight),
                **metric("paired_pure_premium", label, truth, pred, weight, POWER)}

    evidence, final_predictions, scales, dev_scores = [], {}, {}, {}
    for label, fitted in models.items():
        only_dev = checked_predictions(fitted["development"])
        scale = calibration_factor(dy, only_dev, ew)
        scales[label] = scale
        evidence.append(row("development", label, dy, only_dev, ew, "unscaled"))
        score = row("development", label, dy, only_dev*scale, ew, "development_total")
        evidence.append(score)
        dev_scores[label] = score["deviance"]
    selected = min(dev_scores, key=lambda k: (dev_scores[k], k))
    fy = final.amount.to_numpy()/fw
    for label, fitted in models.items():
        p = checked_predictions(fitted["final"])
        final_predictions[label] = checked_predictions(p*scales[label])
        evidence.append(row("final", label, fy, p, fw, "unscaled"))
        evidence.append(row("final", label, fy, final_predictions[label], fw, "development_total"))

    base = per_row_deviance(fy, final_predictions[BASELINE], POWER)
    comparison = []
    for label, p in final_predictions.items():
        if label == BASELINE:
            continue
        difference = base - per_row_deviance(fy, p, POWER)
        improvement = float(np.average(difference, weights=fw))
        lo, hi = bootstrap_delta(difference, fw, SEED+17, repeats=REPEATS)
        comparison.append({"model": label, "baseline": BASELINE, "paired_deviance_improvement": improvement,
                           "relative_improvement": improvement / float(np.average(base, weights=fw)),
                           "conditional_95pct_lo": lo, "conditional_95pct_hi": hi})

    component = []
    for label, data, fit in zip(("development", "final"), (development, final), pair):
        positive = data.ClaimNb.gt(0)
        component.append({"split": label, **metric("paired_count_frequency", BASELINE, data.ClaimNb / data.Exposure,
                                                 fit[0], data.Exposure, 1)})
        component.append({"split": label, **metric("paired_positive_severity", BASELINE,
                                                  data.loc[positive, "amount"]/data.loc[positive, "ClaimNb"],
                                                  fit[1][positive.to_numpy()], data.loc[positive, "ClaimNb"], 2)})
    regional = []
    groups = final.Region.astype(str).to_numpy()
    for label in dict.fromkeys((BASELINE, selected)):
        for region in sorted(set(groups)):
            w = groups == region
            if fw[w].sum() >= 100 and int(final.loc[w, "ClaimNb"].sum()) >= 20:
                regional.append({"region": region,
                                 **row("final", label, fy[w], final_predictions[label][w], fw[w], "development_total")})
    losses = final.amount.to_numpy()
    top = max(1, int(np.ceil(.01*len(final))))
    return {"benchmark": "public paired French motor source loss cost; not a leaderboard",
            "seed": SEED, "split_rule": SPLIT_RULE, "matched_cohorts": identities, "attrition": cohort,
            "chosen_on_development": selected, "selection_rule": "minimum development exposure-weighted calibrated Tweedie deviance; alphabetical tie",
            "global_calibration": {"basis": "sum observed development loss / sum unscaled development expected loss",
                                   "factors": scales, "subgroup_fitting": False},
            "metrics": evidence, "matched_component_metrics_before_pure_premium_scaling": component,
            "final_calibrated_comparison": comparison, "final_region_diagnostics_for_reference_and_selected": regional,
            "model_contracts": {k: v["contract"] for k,v in models.items()},
            "final_amount_tail": {"top_one_pct_policy_share_of_known_loss": float(np.partition(losses, -top)[-top:].sum()/losses.sum()),
                                  "largest_policy_share_of_known_loss": float(losses.max()/losses.sum())},
            "limits": ["All claims in the observed matched loss basis remain uncapped; recorded exposure >1 is retained.",
                       "Exclusions are selective, so A/E and deviance are on the matched loss cohort only.",
                       f"Intervals use {REPEATS} paired policy resamples of fixed calibrated fits; no selection/full parameter or multiple-comparison uncertainty.",
                       "Region rows are descriptive slices, not unseen-region validation. No policy chronology, mix, or outcomes are inferred for missing amounts.",
                       "Not a Kaggle result, a charged premium, a deployable rate or causal evidence."]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True, help="Pinned original OpenML frequency and severity ARFFs")
    parser.add_argument("--out", type=Path, help="Aggregate JSON in a new file; default stdout")
    parser.add_argument("--include-xgboost", action="store_true", help="Include predeclared direct Tweedie boosted trees (requires optional package)")
    args = parser.parse_args(argv)
    try:
        f = parse_arff(read_source(args.data_dir, FREQ, False), FREQ_COLUMNS)
        s = parse_arff(read_source(args.data_dir, SEV, False), SEV_COLUMNS)
        joined, audit = reconcile(f, s)
        with threadpool_limits(limits=1):
            result = paired_comparison(joined, include_xgboost=args.include_xgboost)
        result["sources"] = [dict(**asdict(source), version=1, license="CC0") for source in (FREQ, SEV)]
        result["input_reconciliation"] = [
            {k: None if isinstance(v, (float, np.floating)) and not np.isfinite(v) else v for k, v in row.items()}
            for row in audit
        ]
        result["runtime"] = {k: version(k) for k in ("numpy", "pandas", "scikit-learn")}
        output = json_bytes(result)
        if args.out:
            if args.out.resolve() in {(args.data_dir / src.filename).resolve() for src in (FREQ, SEV)}:
                raise ValueError("Output may not be an input file")
            with args.out.open("xb") as destination:
                destination.write(output)
        else:
            print(output.decode("utf-8"), end="")
    except (ValueError, OSError, ConvergenceWarning) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
