"""Exposure-aware baselines, fixed-configuration GLMs and driver checks."""
import warnings

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import GammaRegressor, PoissonRegressor
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from .data import CATEGORICAL, NUMERIC, bucket, partitions


FAMILIES = {
    "territory": (("Area", "Region", "Density"), "Geography proxies for density, road environment and traffic."),
    "vehicle": (("VehPower", "VehAge", "VehBrand", "VehGas"), "Vehicle characteristics may proxy usage, exposure and loss size."),
    "driver_history": (("DrivAge", "BonusMalus"), "Age and prior rating history may proxy driving experience and risk mix."),
}
ALPHA = 0.001
POWER = 1.5


def fit_glm(train, y, weights, model, exclusions=()):
    numeric = [x for x in NUMERIC if x not in exclusions]
    category = [x for x in CATEGORICAL if x not in exclusions]
    transform = ColumnTransformer(
        [("continuous", StandardScaler(), numeric), ("encodings", OneHotEncoder(handle_unknown="ignore"), category)],
        sparse_threshold=1.0,
    )
    estimator = model(alpha=ALPHA, max_iter=350, tol=1e-6, solver="lbfgs")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", ConvergenceWarning)
            estimator.fit(transform.fit_transform(train), y, sample_weight=weights)
    except ConvergenceWarning:
        raise ValueError("A fixed-configuration GLM did not converge; no score was published") from None
    return lambda sample: checked_predictions(estimator.predict(transform.transform(sample)))


def checked_predictions(y):
    if not np.isfinite(y).all() or (y <= 0).any():
        raise ValueError("Expected finite, positive fitted costs/rates")
    return y


def forecast_pair(train, samples, exclusions=()):
    positive = train["ClaimNb"] > 0
    if not positive.any():
        raise ValueError("Positive training claims are required")
    claim_freq = fit_glm(train, train["ClaimNb"] / train["Exposure"], train["Exposure"],
                         PoissonRegressor, exclusions)
    severity = fit_glm(train.loc[positive], train.loc[positive, "amount"] / train.loc[positive, "ClaimNb"],
                       train.loc[positive, "ClaimNb"], GammaRegressor, exclusions)
    forecast = []
    for sample in samples:
        freq, sev = claim_freq(sample), severity(sample)
        forecast.append((freq, sev, checked_predictions(freq * sev)))
    return forecast


def per_row_deviance(observed, predicted, power):
    observed, predicted = np.asarray(observed, float), np.asarray(predicted, float)
    checked_predictions(predicted)
    if (observed < 0).any() or not np.isfinite(observed).all():
        raise ValueError("Expected finite nonnegative targets")
    if power == 1:
        log_term = np.zeros_like(observed)
        positive = observed > 0
        log_term[positive] = observed[positive] * np.log(observed[positive] / predicted[positive])
        return 2 * (log_term - observed + predicted)
    if power == 2:
        if (observed <= 0).any():
            raise ValueError("Gamma evaluation requires positive loss")
        ratio = observed / predicted
        return 2 * (ratio - 1 - np.log(ratio))
    if not 1 < power < 2:
        raise ValueError("Unsupported evaluation power")
    return 2 * (observed ** (2 - power) / ((1 - power) * (2 - power))
                - observed * predicted ** (1 - power) / (1 - power)
                + predicted ** (2 - power) / (2 - power))


def metric(name, model, observed, predicted, weights, power):
    w = np.asarray(weights, float)
    if not len(w) or not np.isfinite(w).all() or (w <= 0).any():
        raise ValueError("Empty or invalid evaluation weights")
    a, e = float(np.dot(observed, w)), float(np.dot(predicted, w))
    return dict(target=name, model=model, policy_count=len(w), denominator=float(w.sum()),
                actual_total=a, expected_total=e, actual_expected=a / e,
                deviance=float(np.average(per_row_deviance(observed, predicted, power), weights=w)), power=power)


def bootstrap_delta(diff, weights, seed, repeats=160):
    """Fixed-model paired policy bootstrap; not a total model-uncertainty interval."""
    diff, weights = np.asarray(diff), np.asarray(weights)
    rng = np.random.default_rng(seed)
    band = []
    for _ in range(repeats):
        ix = rng.integers(len(diff), size=len(diff))
        band.append(float(np.average(diff[ix], weights=weights[ix])))
    return tuple(map(float, np.quantile(band, [0.025, 0.975])))


def regional_cost(frame, predicted):
    subset = pd.DataFrame({"scope": frame["Region"].astype(str), "policies": 1, "exposure": frame["Exposure"],
                           "actual_amount": frame["amount"], "baseline_amount": predicted * frame["Exposure"]})
    return subset.groupby("scope", sort=True, as_index=False).sum().to_dict("records")


def calibration(frame, predicted):
    subset = pd.DataFrame({"exposure": frame["Exposure"], "actual_amount": frame["amount"],
                           "expected_amount": predicted * frame["Exposure"]})
    result = []
    for dim, grouping in (
        ("portfolio", pd.Series("all", index=frame.index)),
        ("region", frame["Region"]),
        ("risk_decile", pd.qcut(predicted, 10, labels=False, duplicates="drop") + 1),
    ):
        for level, group in subset.groupby(grouping, observed=True):
            a, e = float(group["actual_amount"].sum()), float(group["expected_amount"].sum())
            result.append(dict(dimension=dim, level=level, policy_count=len(group), exposure=group["exposure"].sum(),
                               actual_amount=a, expected_amount=e, actual_expected=a / e))
    return result


SPLIT_NAMES = ("train", "development", "final")


def split_counts(split_frames):
    return [
        dict(split=label, policies=len(x), exposure=x["Exposure"].sum(), reported_claims=x["ClaimNb"].sum(),
             paired_policies=int(x["loss_eligible"].sum()), paired_exposure=x.loc[x["loss_eligible"], "Exposure"].sum())
        for label, x in zip(SPLIT_NAMES, split_frames)
    ]


def evaluate(joined, seed):
    train, development, final = partitions(joined, seed)
    assert set(train["IDpol"]).isdisjoint(development["IDpol"]) and set(train["IDpol"]).isdisjoint(final["IDpol"])
    assert set(development["IDpol"]).isdisjoint(final["IDpol"])
    loss_train, loss_dev, loss_final = [x.loc[x["loss_eligible"]].copy() for x in (train, development, final)]
    cut_counts = split_counts((train, development, final))
    for cut in (train, development, final, loss_train, loss_dev, loss_final):
        if cut.empty or not cut["ClaimNb"].gt(0).any():
            raise ValueError("All public splits require exposure and positive counts")
    broad_model = fit_glm(train, train["ClaimNb"] / train["Exposure"], train["Exposure"], PoissonRegressor)
    broad_pred = broad_model(final)
    broad_mean = train["ClaimNb"].sum() / train["Exposure"].sum()
    metrics = [
        metric("reported_count_frequency", "portfolio_mean", final["ClaimNb"] / final["Exposure"],
               np.full(len(final), broad_mean), final["Exposure"], 1),
        metric("reported_count_frequency", "poisson", final["ClaimNb"] / final["Exposure"], broad_pred, final["Exposure"], 1),
    ]
    base_dev, base_final = forecast_pair(loss_train, (loss_dev, loss_final))
    paired_mean_f = loss_train["ClaimNb"].sum() / loss_train["Exposure"].sum()
    paired_mean_s = loss_train["amount"].sum() / loss_train["ClaimNb"].sum()
    positives = loss_final["ClaimNb"] > 0
    for target, floor, actual, prediction, weights, power in (
        ("paired_count_frequency", paired_mean_f, loss_final["ClaimNb"] / loss_final["Exposure"], base_final[0], loss_final["Exposure"], 1),
        ("paired_positive_severity", paired_mean_s, loss_final.loc[positives, "amount"] / loss_final.loc[positives, "ClaimNb"],
         base_final[1][positives.to_numpy()], loss_final.loc[positives, "ClaimNb"], 2),
        ("paired_pure_premium", paired_mean_f * paired_mean_s, loss_final["amount"] / loss_final["Exposure"], base_final[2], loss_final["Exposure"], POWER),
    ):
        metrics.extend((metric(target, "portfolio_mean", actual, np.full(len(actual), floor), weights, power),
                        metric(target, "poisson_gamma", actual, prediction, weights, power)))
    dev_act = loss_dev["amount"] / loss_dev["Exposure"]
    hold_act = loss_final["amount"] / loss_final["Exposure"]
    dev_err = per_row_deviance(dev_act, base_dev[2], POWER)
    final_err = per_row_deviance(hold_act, base_final[2], POWER)
    dev_buckets = loss_dev["IDpol"].map(lambda key: bucket(key, seed + 17) % 3).to_numpy()
    drivers, driver_slices = [], []
    final_weights = loss_final["Exposure"].to_numpy()
    floor_dev = per_row_deviance(hold_act, np.full(len(hold_act), paired_mean_f * paired_mean_s), POWER)
    gain = floor_dev - final_err
    gain_lo, gain_hi = bootstrap_delta(gain, final_weights, seed + 33)
    comparison = [dict(target="paired_pure_premium", baseline="portfolio_mean", candidate="poisson_gamma",
                       policy_count=len(gain), exposure=float(final_weights.sum()), claims=int(loss_final["ClaimNb"].sum()),
                       improvement=float(np.average(gain, weights=final_weights)),
                       bootstrap_lo=gain_lo, bootstrap_hi=gain_hi,
                       interval_scope="Fixed fits; paired policy bootstrap; no geography or calendar uncertainty")]
    for i, (family, (excluded, hypothesis)) in enumerate(FAMILIES.items()):
        no_dev, no_final = forecast_pair(loss_train, (loss_dev, loss_final), exclusions=excluded)
        dev_gain = per_row_deviance(dev_act, no_dev[2], POWER) - dev_err
        final_gain = per_row_deviance(hold_act, no_final[2], POWER) - final_err
        deltas = []
        for stratum in range(3):
            mask = dev_buckets == stratum
            weights = loss_dev["Exposure"].to_numpy()[mask]
            delta = float(np.average(dev_gain[mask], weights=weights))
            deltas.append(delta)
            driver_slices.append(dict(family=family, dimension="development_bucket", level=stratum + 1,
                                      exposure=float(weights.sum()), policies=int(mask.sum()),
                                      incremental_deviance=delta))
        for region in sorted(loss_final["Region"].unique()):
            mask = loss_final["Region"].eq(region).to_numpy()
            weights = final_weights[mask]
            driver_slices.append(dict(family=family, dimension="heldout_region", level=region,
                                      exposure=float(weights.sum()), policies=int(mask.sum()),
                                      incremental_deviance=float(np.average(final_gain[mask], weights=weights))))
        delta = float(np.average(final_gain, weights=final_weights))
        lo, hi = bootstrap_delta(final_gain, final_weights, seed + 100 + i)
        base_final_deviance = float(np.average(final_err, weights=final_weights))
        fraction = delta / (base_final_deviance + delta) if base_final_deviance + delta > 0 else 0.0
        # A predeclared illustrative screen, not a rate or compliance decision.
        tags = ("predictive_with_heldout_support" if lo > 0 and min(deltas) > 0 and fraction >= 0.005
                else "not_supported" if hi <= 0 else "tentative")
        drivers.append(dict(family=family, included_columns="; ".join(excluded), hypothesis=hypothesis,
                            target="paired_pure_premium", policy_count=len(final_weights), exposure=final_weights.sum(),
                            claims=int(loss_final["ClaimNb"].sum()), heldout_incremental_deviance=delta,
                            heldout_relative_improvement=fraction, bootstrap_lo=lo, bootstrap_hi=hi,
                            positive_development_buckets=sum(d > 0 for d in deltas), designation=tags,
                            interval_scope="Fixed fits; paired policy bootstrap; no geography or calendar uncertainty",
                            placebo_status="not_run",
                            placebo_reason="No defended exchangeability blocks for these correlated factors",
                            caveat="Predictive only; paired cohort is selected; no usable calendar or household IDs"))
    return dict(metrics=metrics, splits=cut_counts, drivers=drivers, driver_slices=driver_slices,
                calibration=calibration(loss_final, base_final[2]), indication=regional_cost(loss_final, base_final[2]), comparison=comparison)
