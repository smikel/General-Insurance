"""Run an independent French motor prior-policy calibration check on 2013 claims."""
import argparse
import hashlib
from importlib.metadata import version
import io
from pathlib import Path
import sys
from urllib.request import urlopen
import warnings

import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import PoissonRegressor
from sklearn.preprocessing import OneHotEncoder
from threadpoolctl import threadpool_limits

from .cli import csv_bytes, json_bytes, write_outputs
from .model import bootstrap_delta, metric, per_row_deviance

CITATION = "https://dutangc.github.io/CASdatasets/reference/pricingame.html"
PACKAGE = "https://dutangc.github.io/CASdatasets/"
REVISION = "a609b07b3a72acde087e2aba54544f5ad30fbb79"
OBJECTS = {
    "pg16trainpol": (1021186, "a63f3ef4638035dd62559770eac298621f76796ab5cf055ae6c7026042654bcd"),
    "pg16trainclaim": (85606, "d1b87f73c7fe74ae698f763e91016a4173d952d4bce75e6882e68e42a9e4297e"),
}
YEARS = (2011, 2012, 2013)
KEY = ["Year", "PolicyID", "LicNb", "BeginDate", "EndDate"]
FEATURES = ["PolicyAgeCateg", "PolicyCateg", "FleetMgt", "Area", "FleetSizeCateg", "PayFreq", "VehiclAge",
            "Deduc", "VehiclNb", "SumInsured", "BusinessType", "ChannelDist", "VehiclPower", "StartQuarter"]
TARGET = "material_claims_settled_in_coverage_year"
UNADJUSTED, PORTFOLIO, PRIOR_GROUP = "glm_unadjusted", "glm_portfolio_adjusted", "glm_prior_policy_adjusted"
SEEN, UNSEEN = "seen_last_year", "not_seen_last_year"
GROUPS = (SEEN, UNSEEN)
FIT = {"alpha": .001, "max_iter": 500, "tol": 1e-7}
PRIOR_EXPECTED = 100.
MIN_CAL_EXPOSURE_SHARE, MIN_CAL_ACTUAL = .10, 100
MIN_RELATIVE_GAIN = .005
SEED, REPEATS = 2013, 400


def url(name):
    return f"https://raw.githubusercontent.com/dutangc/CASdatasets/{REVISION}/data/{name}.rda"


def read_source(name, local):
    size, digest = OBJECTS[name]
    if local is None:
        with urlopen(url(name), timeout=45) as handle:
            payload = handle.read(size + 1)
    else:
        with (local / f"{name}.rda").open("rb") as handle:
            payload = handle.read(size + 1)
    if len(payload) != size or hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError(f"{name} does not match the original CASdatasets release")
    return payload


def decode(name, payload):
    try:
        import rdata
    except ImportError as exc:
        raise ValueError("Install the Python decoder from general_insurance/reserving/requirements-ppci.txt") from exc
    # Coverage dates come from R's integer days since 1970; validate the year and period after decoding.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message='Missing constructor for R class "Date"')
        data = rdata.read_rda(io.BytesIO(payload))
    if list(data) != [name] or not isinstance(data[name], pd.DataFrame):
        raise ValueError(f"Unexpected coverage/claim data frame for {name}")
    return data[name]


def reconcile(policies, claims):
    roles = set(FEATURES) - {"StartQuarter"}
    if not {*KEY, "Exposure", "ClaimNb", *roles} <= set(policies) or not {*KEY, "SettlYear"} <= set(claims):
        raise ValueError("Expected original coverage, rating and claim schema")
    if policies[KEY].isna().any().any() or claims[KEY].isna().any().any() or policies.duplicated(KEY).any():
        raise ValueError("Invalid or duplicate original coverage-period keys")
    if set(policies.Year.unique()) != set(YEARS) or not set(claims.Year.unique()) <= set(YEARS):
        raise ValueError("Expected exactly 2011–2013 coverage years")
    e = policies.Exposure.to_numpy(float)
    target = policies.ClaimNb.to_numpy(float)
    settlement = claims.SettlYear.to_numpy(dtype=float, na_value=np.nan)
    if (not np.isfinite(e).all() or (e <= 0).any() or (e > 1).any()
            or not np.isfinite(target).all() or (target < 0).any() or (target % 1 != 0).any()
            or not np.isfinite(settlement).all() or (settlement % 1 != 0).any()
            or ((settlement != 0) & (settlement < claims.Year.to_numpy(int))).any()):
        raise ValueError("Invalid exposure, recorded claim count or settlement code")

    begin = pd.to_datetime(policies.BeginDate, unit="D")
    end = pd.to_datetime(policies.EndDate, unit="D")
    if begin.isna().any() or end.isna().any() or (end < begin).any() or not (
            begin.dt.year.eq(policies.Year) & end.dt.year.eq(policies.Year)).all():
        raise ValueError("The purported coverage-calendar data do not align")
    # Only the audit uses unmatched/future settlements. Training target uses records
    # whose settlement year equals their coverage year, at the same maturity.
    actual = claims.groupby(KEY, observed=True).size()
    eligible = claims.loc[claims.SettlYear.eq(claims.Year)].groupby(KEY, observed=True).size()
    coverage = policies[[*KEY, "Exposure", "ClaimNb", *(c for c in FEATURES if c != "StartQuarter")]].copy()
    coverage["StartQuarter"] = begin.dt.quarter.astype(str)
    indexed = pd.MultiIndex.from_frame(coverage[KEY])
    counts = actual.reindex(indexed, fill_value=0).to_numpy()
    if len(actual.index.difference(indexed)) or not np.array_equal(counts, target):
        raise ValueError("Claim rows do not agree with every original coverage count")
    coverage[TARGET] = eligible.reindex(indexed, fill_value=0).to_numpy(int)

    # Audit unexpectedly rounded/different exposures without reconstructing them or
    # using the full dates to decide business origin, features or eligibility.
    date_fraction = ((policies.EndDate - policies.BeginDate + 1) / 365).clip(upper=1)
    discrepancies = abs(date_fraction - policies.Exposure).gt(.02)
    report, cuts = [], {}
    for year in YEARS:
        frame = coverage.loc[coverage.Year.eq(year)].copy()
        raw = claims.loc[claims.Year.eq(year)]
        # Track policy identity rather than vehicle identity; absence is not new business.
        if year != YEARS[0]:
            observed = frame.PolicyID.isin(cuts[year - 1].PolicyID)
            frame["prior_group"] = np.where(observed, SEEN, UNSEEN)
        report.append({"coverage_year": year, "coverage_records": len(frame), "distinct_policy_keys": frame.PolicyID.nunique(),
                       "published_earned_exposure": float(frame.Exposure.sum()), "source_reported_claims": len(raw),
                       "target_in_year_settlements": int(frame[TARGET].sum()),
                       "post_year_settlements_not_in_target": int(raw.SettlYear.gt(year).sum()),
                       "unknown_settlement_zero_code": int(raw.SettlYear.eq(0).sum()),
                       "exposure_difference_over_two_percentage_points": int(discrepancies.loc[frame.index].sum()),
                       "prior_year_seen_records": int(frame["prior_group"].eq(SEEN).sum()) if year != YEARS[0] else None})
        cuts[year] = frame
    return cuts, report


def targets(frame):
    exposure = frame.Exposure.to_numpy(float)
    return frame[TARGET].to_numpy(float) / exposure, exposure


def design(frame):
    return frame[FEATURES].astype("string").fillna("__missing__").astype(str).set_axis(FEATURES, axis="columns")


def predict_glm(train, later):
    encoded = OneHotEncoder(handle_unknown="ignore")
    model = PoissonRegressor(**FIT)
    rate, weight = targets(train)
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        try:
            model.fit(encoded.fit_transform(design(train)), rate, sample_weight=weight)
        except ConvergenceWarning as exc:
            raise ValueError("Fixed Poisson GLM did not converge") from exc
    return model.predict(encoded.transform(design(later)))


def calibration_group(frame, forecast):
    source, w = targets(frame)
    actual, expected = source * w, np.asarray(forecast) * w
    chosen = frame.prior_group.to_numpy()
    if set(chosen) != set(GROUPS) or not np.isfinite(expected).all() or (expected <= 0).any():
        raise ValueError("Invalid prior-year calibration support")
    c = actual.sum() / expected.sum()
    preliminary = []
    for group in GROUPS:
        ix = chosen == group
        a, e, exposure = int(round(float(actual[ix].sum()))), float(expected[ix].sum()), float(w[ix].sum())
        if a < MIN_CAL_ACTUAL or exposure / w.sum() < MIN_CAL_EXPOSURE_SHARE:
            raise ValueError("Prior-policy cohort lacks predeclared 2012 support")
        shrink = (a + PRIOR_EXPECTED * c) / (e + PRIOR_EXPECTED)
        preliminary.append({"prior_group": group, "policies": frame.loc[ix, "PolicyID"].nunique(),
                            "coverage_records": int(ix.sum()), "earned_exposure": exposure, "actual": a,
                            "expected_from_2011_glm": e, "raw_actual_expected": a / e,
                            "pooled_multiplier": c, "credibility_before_center": shrink})
    scale = sum(r["actual"] for r in preliminary) / sum(
        r["expected_from_2011_glm"] * r["credibility_before_center"] for r in preliminary)
    for row in preliminary:
        row["centering_multiplier"] = scale
        row["frozen_segment_multiplier"] = row["credibility_before_center"] * scale
    return c, preliminary


def fit_frozen(cuts):
    previous, mid, final = (cuts[y] for y in YEARS)
    calibration_forecast = predict_glm(previous, mid)
    pooled, correction = calibration_group(mid, calibration_forecast)
    prior = {row["prior_group"]: row["frozen_segment_multiplier"] for row in correction}
    if not set(final.prior_group.unique()) <= set(prior):
        raise ValueError("Final cohort contains an unexpected prior-policy status")
    base = predict_glm(pd.concat([previous, mid], ignore_index=True), final)
    return {UNADJUSTED: base, PORTFOLIO: base * pooled,
            PRIOR_GROUP: base * final.prior_group.map(prior).to_numpy(float)}, correction


def assess(frame, forecasts):
    actual, w = targets(frame)
    groups = frame.prior_group.to_numpy()
    metrics = []
    for cohort, mask in (("all", np.ones(len(w), dtype=bool)),
                          *((group, groups == group) for group in GROUPS)):
        for model, pred in forecasts.items():
            metrics.append({"cohort": cohort, "distinct_policy_keys": frame.loc[mask, "PolicyID"].nunique(),
                            **metric(TARGET, model, actual[mask], pred[mask], w[mask], 1)})
    loss = {model: per_row_deviance(actual, pred, 1) for model, pred in forecasts.items()}
    _, ix = np.unique(frame.PolicyID.to_numpy(int), return_inverse=True)
    cw = np.bincount(ix, weights=w)
    diffs = []
    for model in (UNADJUSTED, PORTFOLIO):
        gap = loss[model] - loss[PRIOR_GROUP]
        # Resample policies, not their overlapping vehicle/endorsement records.
        reduced = np.bincount(ix, weights=w * gap) / cw
        ci = bootstrap_delta(reduced, cw, SEED, repeats=REPEATS)
        absolute = float(np.average(gap, weights=w))
        diffs.append({"comparator": model, "comparator_minus_prior_group_deviance": absolute,
                      "relative_improvement": absolute / float(np.average(loss[model], weights=w)),
                      "paired_policy_cluster_lo": ci[0], "paired_policy_cluster_hi": ci[1],
                      "distinct_policy_clusters": len(cw)})
    group = {r["model"]: r["actual_expected"] for r in metrics if r["cohort"] == UNSEEN}
    unseen_gap = {"portfolio_absolute_log_ae_error": float(abs(np.log(group[PORTFOLIO]))),
                  "prior_absolute_log_ae_error": float(abs(np.log(group[PRIOR_GROUP])))}
    promising = (all(x["relative_improvement"] >= MIN_RELATIVE_GAIN and x["paired_policy_cluster_lo"] > 0 for x in diffs)
                 and unseen_gap["prior_absolute_log_ae_error"] <= unseen_gap["portfolio_absolute_log_ae_error"])
    return metrics, diffs, {"research_screen_passed": bool(promising), **unseen_gap}


def report(population, calibration, metrics, diffs, screen):
    lines = ["# French motor material damage: independently testing a prior-policy correction", "",
             "The target is material-damage claims **settled within the same coverage year**, not all reported claims. "
             "Its prior-policy flag uses previous-year coverage records only; it does not identify new business.",
             "", "| Coverage year | Records | Earned years | Published counts | In-year settlements | Later settlements | Unknown |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for r in population:
        lines.append(f"| {r['coverage_year']} | {r['coverage_records']:,} | {r['published_earned_exposure']:,.2f} "
                     f"| {r['source_reported_claims']:,} | {r['target_in_year_settlements']:,} | "
                     f"{r['post_year_settlements_not_in_target']:,} | {r['unknown_settlement_zero_code']:,} |")
    lines += ["", "## 2012 out-of-time calibration, frozen before 2013", "",
              "| Previous-year group | Actual | Expected from 2011 fit | Raw A/E | Pooled multiplier | Group multiplier |",
              "|---|---:|---:|---:|---:|---:|"]
    for r in calibration:
        lines.append(f"| {r['prior_group']} | {r['actual']} | {r['expected_from_2011_glm']:.1f} "
                     f"| {r['raw_actual_expected']:.4f} | {r['pooled_multiplier']:.4f} | {r['frozen_segment_multiplier']:.4f} |")
    lines += ["", "## Fixed 2013 holdout", "",
              "| Cohort | Model | Records | Actual settled | Expected | A/E | Exposure-normalized deviance |",
              "|---|---|---:|---:|---:|---:|---:|"]
    for r in metrics:
        lines.append(f"| {r['cohort']} | {r['model']} | {r['policy_count']:,} | {r['actual_total']:,.0f} | "
                     f"{r['expected_total']:,.1f} | {r['actual_expected']:.4f} | {r['deviance']:.7f} |")
    lines += ["", "| Comparator vs prior-policy adjustment | Comparator minus adjusted deviance | Paired 95% interval |",
              "|---|---:|---:|"]
    for r in diffs:
        lines.append(f"| {r['comparator']} | {r['comparator_minus_prior_group_deviance']:+.7f} | "
                     f"[{r['paired_policy_cluster_lo']:+.7f}, {r['paired_policy_cluster_hi']:+.7f}] |")
    lines += ["", ("Promising on this single held-out cohort; still not approved for production." if screen["research_screen_passed"]
                   else "The prior-policy adjustment does not clear the preregistered research screen; do not promote it."),
              "", "Pairs are resampled by policy with predictions held fixed. No Spanish parameters, competition outcomes, "
              "future settlement labels, or 2013 targets are used in fitting. The source provides a retrospective "
              "calendar extract, not a policy-level contemporaneous record or a true all-claims maturity measure.",
              "", f"[Source publication and variables]({CITATION}) · [Package and licence]({PACKAGE})."]
    return ("\n".join(lines) + "\n").encode()


def run(local, out):
    matrices = {name: decode(name, read_source(name, local)) for name in OBJECTS}
    cuts, population = reconcile(matrices["pg16trainpol"], matrices["pg16trainclaim"])
    if len(matrices["pg16trainpol"]) != 87228 or len(matrices["pg16trainclaim"]) != 4568:
        raise ValueError("Source census differs from the original 2016 study")
    with threadpool_limits(limits=1):
        forecasts, calibration = fit_frozen(cuts)
        metrics, diffs, screen = assess(cuts[2013], forecasts)
    outputs = {f"{name}.csv": csv_bytes(table) for name, table in
               (("population", population), ("calibration_2012", calibration),
                ("held_out_2013", metrics), ("paired_comparison", diffs))}
    outputs["REPORT.md"] = report(population, calibration, metrics, diffs, screen)
    files = [Path(__file__), Path(__file__).with_name("cli.py"), Path(__file__).with_name("model.py")]
    manifest = {
        "schema": "gi-french-prior-policy-v1", "source_notice": CITATION, "package_license": "GPL (>=2)",
        "revision": REVISION, "inputs": {k: {"size": v[0], "sha256": v[1], "url": url(k)} for k, v in OBJECTS.items()},
        "code_sha256": hashlib.sha256(b"\0".join(p.read_bytes() for p in files)).hexdigest(), "target": TARGET,
        "availability_rule": "only claim records with SettlYear equal to the coverage year; zero code excluded",
        "prior_policy_flag": "PolicyID appears in immediately preceding published calendar; not new business",
        "rating_features": FEATURES, "exposure": "source coverage Exposure, used only as weight/offset",
        "calibration_model_fit": 2011, "residual_calibration": 2012, "final_model_fit": [2011, 2012], "fixed_final_test": 2013,
        "glm": FIT, "credibility_prior_expected_claims": PRIOR_EXPECTED,
        "minimum_calibration_exposure_share": MIN_CAL_EXPOSURE_SHARE, "minimum_calibration_claims": MIN_CAL_ACTUAL,
        "minimum_relative_deviance_gain": MIN_RELATIVE_GAIN, "fixed_policy_cluster_bootstrap_repeats": REPEATS,
        "bootstrap_seed": SEED, "research_screen": screen, "kaggle": "no scoring; public labelled research only",
        "runtime": {p: version(p) for p in ("numpy", "pandas", "scikit-learn", "threadpoolctl", "rdata")},
        "file_sha256": {k: hashlib.sha256(v).hexdigest() for k, v in outputs.items()},
    }
    outputs["manifest.json"] = json_bytes(manifest)
    dest = out / hashlib.sha256(outputs["manifest.json"]).hexdigest()
    if dest.exists():
        if set(p.name for p in dest.iterdir()) != set(outputs) or any((dest / k).read_bytes() != v for k, v in outputs.items()):
            raise ValueError("Immutable run mismatch; no existing output changed")
    else:
        write_outputs(dest, outputs)
    return dest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, help="Directory with the two unchanged RDA files; defaults to public source")
    parser.add_argument("--out", type=Path, default=Path("runs/retail/french_motor_prior_policy"))
    args = parser.parse_args(argv)
    try:
        output = run(args.data_dir, args.out)
    except (OSError, ValueError) as exc:
        print(f"French prior-policy benchmark stopped: {exc}", file=sys.stderr)
        return 1
    print(f"French prior-policy benchmark: {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
