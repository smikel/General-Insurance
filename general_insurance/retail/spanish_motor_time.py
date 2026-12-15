"""Audit out-of-period motor claim frequency on a licensed Spanish portfolio."""
import argparse
import hashlib
from importlib.metadata import version
import io
from pathlib import Path, PurePosixPath
import sys
from urllib.request import Request, urlopen
import warnings
import zipfile

import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import PoissonRegressor
from sklearn.preprocessing import OneHotEncoder
from threadpoolctl import threadpool_limits

from ..pricing_lab.adapters import fit_estimator
from .cli import csv_bytes, json_bytes, write_outputs
from .model import bootstrap_delta, metric, per_row_deviance

SOURCE = "https://doi.org/10.17632/sw4jmdb2sm.1"
PAPER = "https://doi.org/10.1016/j.dib.2026.112883"
DOWNLOAD = "https://data.mendeley.com/public-api/zip/sw4jmdb2sm/download/1"
MEMBER = "Dataset of motor insurance portfolio.csv"
SIZE = 94_710_312
DIGEST = "6a47d19d5278a049ea0aeaf39c955cc26068639bdc58cb4523b201e740f0faf4"
ROWS = 354_140
YEARS = (2022, 2023, 2024)
COUNT, EXPOSURE = "liability_property_claims", "liability_exposure"
TARGET = "third_party_material_damage_reported_claims"
SEED, REPEATS = 2024, 240
MIN_ROWS, MATERIAL_EXPOSURE_SHARE, MATERIAL_CLAIMS = 100, .02, 100
GBM = {"max_iter": 120, "learning_rate": .06, "max_leaf_nodes": 15, "min_samples_leaf": 350,
       "l2_regularization": 1., "random_state": SEED}
GLM = {"alpha": .001, "max_iter": 500, "tol": 1e-7}
BASE, CHALLENGER = "poisson_glm", "poisson_gbm"
TRAINED = (BASE, CHALLENGER)
BANDS = {
    # Predeclared ages, declared insured EUR value, and vehicle performance.
    "driver_age": (16, 105, (25, 35, 50, 65, 75)),
    "licence_tenure": (0, 90, (2, 5, 10, 25, 45)),
    "vehicle_age": (0, 100, (1, 3, 6, 10, 15, 20)),
    "vehicle_value": (1, 5_000_000, (5_000, 12_000, 20_000, 35_000, 60_000)),
    "power_to_weight_ratio": (.001, 1_000, (7, 10, 13, 16, 20)),
}
FAMILIES = {
    "driver": ("driver_age", "licence_tenure"),
    "vehicle": ("vehicle_age", "vehicle_value", "power_to_weight_ratio", "seats", "fuel_type", "vehicle_brand"),
    "policy": ("policy_type", "payment_frequency"),
    "environment": ("municipality_type", "circulation_area"),
}
FEATURES = tuple(x for roles in FAMILIES.values() for x in roles)
NEEDED = {"insured_id", "year", COUNT, EXPOSURE, "age_driving_licence", "business_type", *FEATURES} - {"licence_tenure"}
MISSING, OTHER = "__missing__", "__other_or_unseen__"


def source_bytes(path):
    if path is not None:
        with path.open("rb") as handle:
            raw = handle.read(SIZE + 1)
    else:
        request = Request(DOWNLOAD, headers={"User-Agent": "General-Insurance-Research/1.0", "Accept": "application/zip, */*"})
        with urlopen(request, timeout=60) as handle:
            raw = handle.read(SIZE + 1)
    if raw[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                matches = [info for info in archive.infolist() if PurePosixPath(info.filename).name == MEMBER]
                if len(matches) != 1 or matches[0].file_size != SIZE:
                    raise ValueError("ZIP does not contain exactly one original data member")
                with archive.open(matches[0]) as file:
                    raw = file.read(SIZE + 1)
        except zipfile.BadZipFile as exc:
            raise ValueError("Official archive is incomplete or corrupt") from exc
    if len(raw) != SIZE or hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("CSV digest differs from the original Mendeley version 1 release")
    return raw


def read_book(raw):
    frame = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig", sep=";", usecols=sorted(NEEDED),
                        dtype={"insured_id": "string", "business_type": "string"}, low_memory=False)
    if len(frame) != ROWS:
        raise ValueError("Source census does not match original version 1")
    return frame


def population(frame):
    if set(frame.year.unique()) != set(YEARS) or frame.insured_id.isna().any() or frame.duplicated(["insured_id", "year"]).any():
        raise ValueError("Expected nonmissing unique policy-year rows for exactly 2022–2024")
    c, e = frame[COUNT].to_numpy(float), frame[EXPOSURE].to_numpy(float)
    if not (np.isfinite(c).all() and np.isfinite(e).all()) or (c < 0).any() or (c % 1 != 0).any() or (e < 0).any():
        raise ValueError("Expected nonnegative integer counts and nonnegative finite liability exposure")
    years, audit = {}, []
    seen = set()
    for year in YEARS:
        rows = frame.loc[frame.year.eq(year)]
        eligible = rows.loc[rows[EXPOSURE].gt(0)].copy()
        eligible["previously_observed"] = np.where(eligible.insured_id.isin(seen), "previously seen", "not previously seen")
        audit.append({"year": year, "source_policy_years": len(rows), "source_claims": int(rows[COUNT].sum()),
                      "zero_exposure_policy_years": int(rows[EXPOSURE].eq(0).sum()),
                      "claims_on_zero_exposure": int(rows.loc[rows[EXPOSURE].eq(0), COUNT].sum()),
                      "exposure_over_one_year_rows": int(rows[EXPOSURE].gt(1).sum()),
                      "eligible_policy_years": len(eligible), "eligible_policy_year_exposure": float(eligible[EXPOSURE].sum()),
                      "eligible_claims": int(eligible[COUNT].sum()),
                      "eligible_previous_published_year": int(eligible.previously_observed.eq("previously seen").sum())})
        if eligible.empty or not eligible[COUNT].gt(0).any():
            raise ValueError("Every calendar year must have positive exposure and actual claims")
        years[year] = eligible
        seen.update(rows.insured_id)
    return years, audit


def _categorical(series):
    v = series.astype("string").str.strip().str.upper()
    return v.mask(v.eq("")).fillna(MISSING)


def _bands(series, lo, hi, edges):
    values = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float, na_value=np.nan)
    groups = (f"<{edges[0]}", *(f"{a}–<{b}" for a, b in zip(edges[:-1], edges[1:])), f"{edges[-1]}+")
    labels = np.asarray(groups, dtype=object)[np.searchsorted(edges, values, side="right")]
    labels[~np.isfinite(values) | (values < lo) | (values > hi)] = MISSING
    return labels


def features(frame):
    """Make only the approved features; raw year, source IDs and outcomes are never features."""
    cols = []
    licence_year = pd.to_numeric(frame["age_driving_licence"], errors="coerce").astype(float)
    licence_year = licence_year.where(licence_year.between(1900, 2100))
    years_licensed = frame["year"] - licence_year
    for role in FEATURES:
        source = years_licensed if role == "licence_tenure" else frame[role]
        cols.append(pd.Series(_bands(source, *BANDS[role]), index=frame.index, name=role) if role in BANDS
                    else _categorical(source).rename(role))
    return pd.concat(cols, axis=1)


def prepare(fit, score):
    # Both estimators share a basis, and the category rule is learned only on fit rows.
    x, applied = features(fit), features(score)
    levels = {}
    missing = {c: int(x[c].eq(MISSING).sum()) for c in FEATURES}
    for c in FEATURES:
        census = x[c].value_counts()
        levels[c] = sorted(census.index[census >= MIN_ROWS])
        x[c] = x[c].where(x[c].isin(levels[c]), OTHER)
        applied[c] = applied[c].where(applied[c].isin(levels[c]), OTHER)
    encode = OneHotEncoder(categories=[sorted([*levels[c], OTHER]) for c in FEATURES], handle_unknown="error")
    a = encode.fit_transform(x)
    b = encode.transform(applied)
    audit = [{"feature": c, "basis_columns": len(encode.categories_[i]),
              "fit_rows_missing_before_pooling": missing[c],
              "fit_rows_other_or_unseen": int(x[c].eq(OTHER).sum()),
              "evaluation_rows_other_or_unseen": int(applied[c].eq(OTHER).sum())}
             for i, c in enumerate(FEATURES)]
    groups = {}
    starts = np.cumsum([0] + [len(z) for z in encode.categories_])
    for family, roles in FAMILIES.items():
        excluded = np.zeros(a.shape[1], dtype=bool)
        for c in roles:
            j = FEATURES.index(c)
            excluded[starts[j]:starts[j + 1]] = True
        groups[family] = ~excluded
    return a, b, groups, audit


def forecast(kind, a, annual_rate, weights, b):
    if kind == BASE:
        estimator = PoissonRegressor(**GLM)
        with warnings.catch_warnings():
            warnings.simplefilter("error", ConvergenceWarning)
            try:
                estimator.fit(a, annual_rate, sample_weight=weights)
            except ConvergenceWarning as exc:
                raise ValueError("Predeclared GLM did not converge") from exc
        return estimator.predict(b)
    if kind != CHALLENGER:
        raise ValueError("Unexpected forecast method")
    return fit_estimator("gbm", "frequency", a, annual_rate, weights, GBM).predict(b)


def targets(frame):
    e = frame[EXPOSURE].to_numpy(float)
    return frame[COUNT].to_numpy(float) / e, e


def predict_fold(train, score, models=TRAINED):
    x, z, groups, fields = prepare(train, score)
    rate, e = targets(train)
    full = {"portfolio_mean": np.repeat(np.average(rate, weights=e), len(score))}
    ablations = {}
    for kind in models:
        full[kind] = forecast(kind, x, rate, e, z)
        for family, keep in groups.items():
            ablations[kind, family] = forecast(kind, x[:, keep], rate, e, z[:, keep])
    return full, ablations, fields


def compare_scores(train, score, stage, seed):
    full, ablations, fields = predict_fold(train, score)
    actual, earned = targets(score)
    numeric = {model: per_row_deviance(actual, pred, 1) for model, pred in full.items()}
    outcomes = [{"stage": stage, **metric(TARGET, model, actual, pred, earned, 1)} for model, pred in full.items()]
    d = numeric[BASE] - numeric[CHALLENGER]
    interval = bootstrap_delta(d, earned, seed, repeats=REPEATS)
    pair = [{"stage": stage, "glm_minus_gbm_deviance": float(np.average(d, weights=earned)),
             "paired_fixed_model_lo": interval[0], "paired_fixed_model_hi": interval[1]}]
    audit = []
    for (kind, family), pred in ablations.items():
        delta = per_row_deviance(actual, pred, 1) - numeric[kind]
        low, high = bootstrap_delta(delta, earned, seed, repeats=REPEATS)
        audit.append({"stage": stage, "model": kind, "omitted_family": family,
                      "feature_list": "; ".join(FAMILIES[family]), "omitted_minus_full_deviance":
                      float(np.average(delta, weights=earned)), "paired_fixed_model_lo": low,
                      "paired_fixed_model_hi": high,
                      "direction": "helps" if low > 0 else "hurts" if high < 0 else "unclear"})
    # Shared diagnostics for all models; no raw policy IDs or individual scored rows are written.
    dimensions = {"business_type": _categorical(score.business_type), "prior_published_policy": score.previously_observed,
                  "driver_age_band": features(score).driver_age, "cover": _categorical(score.policy_type)}
    calibration = []
    for dim, groups in dimensions.items():
        for level in sorted(groups.unique()):
            mask = groups.eq(level).to_numpy(dtype=bool)
            for kind, pred in full.items():
                r = metric(TARGET, kind, actual[mask], pred[mask], earned[mask], 1)
                share = r["denominator"] / earned.sum()
                calibration.append({"stage": stage, "dimension": dim, "segment": level,
                                    "earned_exposure_share": share,
                                    "material": bool(share >= MATERIAL_EXPOSURE_SHARE and r["actual_total"] >= MATERIAL_CLAIMS),
                                    **r})
    return {"scores": outcomes, "paired_comparison": pair, "driver_ablation": audit,
            "feature_support": [dict(r, stage=stage) for r in fields], "calibration": calibration}


def evaluate(years):
    stages = (("2023_validation", years[2022], years[2023]),
              ("2024_fixed_holdout", pd.concat([years[2022], years[2023]], ignore_index=True), years[2024]))
    checks = [compare_scores(train, test, name, SEED + j) for j, (name, train, test) in enumerate(stages)]
    return {name: [row for result in checks for row in result[name]] for name in checks[0]}


def markdown(tables):
    rows = tables["scores"]
    final = {row["model"]: row for row in rows if row["stage"] == "2024_fixed_holdout"}
    newest = tables["paired_comparison"][-1]
    gbm = final[CHALLENGER]
    observed = gbm["actual_total"]
    error = abs(gbm["expected_total"] / observed - 1)
    screen = all(c["glm_minus_gbm_deviance"] > 0 for c in tables["paired_comparison"])
    ready = screen and newest["paired_fixed_model_lo"] > 0 and error <= .05
    text = ["# Spanish motor liability: chronological pricing benchmark", "",
            "Reported third-party material-damage count per earned liability exposure. "
            "No premiums, losses or outcomes are used as predictors. No Kaggle submissions or scores.", "",
            "| Stage | Model | Policy-years | Earned years | Actual claims | Expected claims | Poisson deviance |",
            "|---|---|---:|---:|---:|---:|---:|"]
    for r in rows:
        text.append(f"| {r['stage']} | {r['model']} | {r['policy_count']:,} | {r['denominator']:,.1f} | "
                    f"{r['actual_total']:,.0f} | {r['expected_total']:,.1f} | {r['deviance']:.7f} |")
    text += ["", f"2024 paired GLM minus GBM: {newest['glm_minus_gbm_deviance']:+.7f}; "
             f"policy bootstrap 95% [{newest['paired_fixed_model_lo']:+.7f}, "
             f"{newest['paired_fixed_model_hi']:+.7f}], conditional on these estimates.", "",
             "Challenger clears this research screen for further testing only." if ready else
             "Challenger does not clear the predeclared research screen; keep the baseline.", "",
             "## What the portfolio average hides", "",
             "| 2024 slice | Actual claims | GLM actual / expected | GBM actual / expected |",
             "|---|---:|---:|---:|"]
    slices = [r for r in tables["calibration"] if r["stage"] == "2024_fixed_holdout"
              and r["dimension"] in {"business_type", "prior_published_policy"}]
    for r in (row for row in slices if row["model"] == BASE):
        other = next(row for row in slices if row["dimension"] == r["dimension"]
                     and row["segment"] == r["segment"] and row["model"] == CHALLENGER)
        label = {"NB": "Insurer flag: new business", "P": "Insurer flag: portfolio"}.get(r["segment"], r["segment"])
        text.append(f"| {label} | {r['actual_total']:,.0f} | {r['actual_expected']:.3f} | {other['actual_expected']:.3f} |")
    text += ["", "The insurer business-origin flag and the prior-published-cohort match are different views of the same book.",
             "", "## Does the GLM still need these inputs on later actual claims?", "",
             "| Omitted family | Added deviance in 2023 | Added deviance in 2024 |",
             "|---|---:|---:|"]
    for family in FAMILIES:
        evidence = {r["stage"]: r for r in tables["driver_ablation"] if
                    r["model"] == BASE and r["omitted_family"] == family}
        vals = " | ".join(f"{r['omitted_minus_full_deviance']:+.6f} ({r['direction']})"
                          for r in (evidence["2023_validation"], evidence["2024_fixed_holdout"]))
        text.append(f"| {family} | {vals} |")
    text += ["", "Family ablations show incremental predictive evidence conditional on the other inputs and fixed fit. "
             "They do not identify causal drivers. The CSV includes both models and all intervals.", "",
             "The cohort is one insurer, retrospective, with earned exposure and no official competition test labels, "
             "claim maturity vintage, future data or controlled intervention.", "",
             f"[Versioned data]({SOURCE}) · [Peer-reviewed codebook]({PAPER})."]
    return ("\n".join(text) + "\n").encode()


def run(payload, out):
    years, population_audit = population(read_book(payload))
    with threadpool_limits(limits=1):
        tables = evaluate(years)
    tables["population"] = population_audit
    outputs = {f"{key}.csv": csv_bytes(rows) for key, rows in tables.items()}
    outputs["REPORT.md"] = markdown(tables)
    files = (Path(__file__), Path(__file__).with_name("model.py"), Path(__file__).with_name("cli.py"),
             Path(__file__).parent.parent / "pricing_lab" / "adapters.py")
    manifest = {"schema": "gi-spanish-motor-time-v1", "source": SOURCE, "paper": PAPER, "license": "CC BY 4.0",
                "csv_sha256": DIGEST, "csv_bytes": SIZE, "source_rows": ROWS,
                "code_sha256": hashlib.sha256(b"\x00".join(p.read_bytes() for p in files)).hexdigest(),
                "target": COUNT, "exposure": EXPOSURE, "validation": {"fit": [2022], "test": 2023},
                "frozen_test": {"fit": [2022, 2023], "test": 2024},
                "excluded": "identifiers, status, premium, claims, incurred, bonus, business origin; exposure used only as weight",
                "bands": BANDS, "feature_families": FAMILIES, "rare_support_rows": MIN_ROWS,
                "glm": GLM, "gbm": GBM, "bootstrap_seed": SEED, "bootstrap_repeats": REPEATS,
                "minimum_exposure_share": MATERIAL_EXPOSURE_SHARE, "minimum_actual_claims": MATERIAL_CLAIMS,
                "unofficial_status": "Not comparable with hidden Kaggle scoring partitions; no submission",
                "engine": {p: version(p) for p in ("numpy", "pandas", "scipy", "scikit-learn", "threadpoolctl")},
                "file_sha256": {k: hashlib.sha256(v).hexdigest() for k, v in outputs.items()}}
    outputs["manifest.json"] = json_bytes(manifest)
    dest = out / hashlib.sha256(outputs["manifest.json"]).hexdigest()
    if dest.exists():
        if set(p.name for p in dest.iterdir()) != set(outputs) or any((dest / k).read_bytes() != v for k, v in outputs.items()):
            raise ValueError("Immutable run mismatch; no prior output overwritten")
    else:
        write_outputs(dest, outputs)
    return dest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Unmodified licensed Mendeley CSV or public ZIP; defaults to official public download")
    parser.add_argument("--out", type=Path, default=Path("runs/retail/spanish_motor_time"))
    args = parser.parse_args(argv)
    try:
        origin = "local source" if args.input else "public Mendeley archive (about 25 MB)"
        print(f"Reading {origin} and verifying the publisher's CSV digest…", file=sys.stderr, flush=True)
        payload = source_bytes(args.input)
        print("Fitting GLM, GBM, and driver ablations for the 2023 and 2024 cohorts…", file=sys.stderr, flush=True)
        dest = run(payload, args.out)
    except (ValueError, OSError) as exc:
        print(f"Spanish motor holdout stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Spanish motor holdout: {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
