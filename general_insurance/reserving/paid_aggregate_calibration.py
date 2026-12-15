"""Compare historical signed cash calibration on untouched CAS other liability."""
import argparse
from collections import defaultdict
import hashlib
from importlib.metadata import version
from math import fsum, isfinite
from pathlib import Path
import random
from statistics import median
import sys
from urllib.request import urlopen

from threadpoolctl import threadpool_limits

from . import lagged_paid_gbm as base
from .__main__ import csv_bytes, immutable_write, json_bytes
from .core import SOURCE_UNIT

URL = base.ROOT + "othliab_pos_98-07.csv"
SIZE, SHA = 1609342, "f514136de4be7b5ac114346709c309cd2464861e9fbb683051849f9fa6eadc50"
RAW = (base.CL, base.BASE)
PAIRED = {model: f"{model}_calibrated" for model in RAW}
METHODS = tuple(name for model in RAW for name in (model, PAIRED[model]))
MIN_COVERAGE, MIN_BIAS_GAIN, MAX_WAPE_COST = .90, .02, .005
DRAWS, SEED = 500, 1612


def read_source(path):
    if path is None:
        with urlopen(URL, timeout=45) as handle:
            raw = handle.read(SIZE + 1)
    else:
        with path.open("rb") as handle:
            raw = handle.read(SIZE + 1)
    if len(raw) != SIZE or hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError("Source does not match the pinned original CAS other-liability CSV")
    return raw


def fit_factors(visible):
    """Only the 2007-and-earlier map is permitted in architecture and ratio fitting."""
    if any(row.calendar > base.FINAL for row in visible.values()):
        raise ValueError("Calibration cannot see a cell past the frozen valuation")
    candidates = []
    for year in base.TUNING:
        last, values, audit = base.forecast(base.cut(visible, year), year, {k: (base.BASE,) for k in base.GRID})
        for name in base.GRID:
            matched, cover = base.assessment(visible, year, last, values, name)
            coverage = cover["matched_abs_share"]
            if not coverage or coverage < MIN_COVERAGE:
                raise ValueError(f"The pre-final {year + 1} cash diagonal lacks 90% matched support; calibration not fitted")
            for r in base.metrics(matched, RAW, "all"):
                candidates.append({"valuation": year, "observed_cash_calendar": year + 1,
                                   "last_model_label_calendar": audit["last_label_calendar"],
                                   "shape": name, "matched_abs_cash_coverage": coverage, **r})
    candidate_scores = {}
    for name in base.GRID:
        rows = [r for r in candidates if r["shape"] == name and r["model"] == base.BASE]
        candidate_scores[name] = fsum(r["absolute_error"] for r in rows) / fsum(r["abs_actual_cash"] for r in rows)
    chosen = min(base.GRID, key=lambda name: (candidate_scores[name], list(base.GRID).index(name)))
    audit, factors = [], {}
    for model in RAW:
        keep = [r for r in candidates if r["shape"] == chosen and r["model"] == model]
        if not all(r["actual_cash"] > 0 and r["expected_cash"] > 0 for r in keep):
            raise ValueError("Positive earlier net aggregate actual and forecast are required; calibration not fitted")
        ratios = [r["actual_cash"] / r["expected_cash"] for r in keep]
        factors[model] = median(ratios)
        for r, ratio in zip(keep, ratios, strict=True):
            audit.append({"model": model, "valuation": r["valuation"], "cash_calendar": r["observed_cash_calendar"],
                          "training_label_calendar_limit": r["last_model_label_calendar"],
                          "matched_records": r["matched"], "absolute_cash_coverage": r["matched_abs_cash_coverage"],
                          "actual_net_cash": r["actual_cash"], "unadjusted_net_forecast": r["expected_cash"],
                          "observed_cash_ratio": ratio, "selected_multiplier": factors[model]})
    return chosen, factors, candidate_scores, candidates, audit


def apply_factors(values, multipliers):
    result = {}
    for model in RAW:
        m = multipliers[model]
        if not isfinite(m) or m <= 0:
            raise ValueError("A frozen multiplier is not finite and strictly positive")
        result[model] = values[model]
        result[PAIRED[model]] = values[model] * m
    return result


def conditional_sensitivity(matched, model):
    """Fixed forecasts; draw insurer clusters containing all their signed cells."""
    adjusted = PAIRED[model]
    buckets = defaultdict(list)
    for a, actual, values in matched:
        before, after = values[model] - actual, values[adjusted] - actual
        buckets[a.cell.entity].append((before, after, abs(after) - abs(before), abs(actual)))
    clusters = [tuple(fsum(x[j] for x in group) for j in range(4)) for _, group in sorted(buckets.items())]
    rng = random.Random(SEED)
    pairs = []
    for _ in range(DRAWS):
        sample = rng.choices(clusters, k=len(clusters))
        old, new, w, d = (fsum(x[j] for x in sample) for j in range(4))
        if d > 0:
            pairs.append(((abs(old) - abs(new)) / d, w / d))
    if not pairs:
        raise ValueError("No positive cash denominator in the conditional insurer resampling")
    ranges = [sorted(x[i] for x in pairs) for i in (0, 1)]
    low, high = int(.025 * (len(pairs) - 1)), int(.975 * (len(pairs) - 1))
    return {"valid_draws": len(pairs), "entity_clusters": len(clusters),
            "absolute_bias_gain_lo": ranges[0][low], "absolute_bias_gain_hi": ranges[0][high],
            "wape_cost_lo": ranges[1][low], "wape_cost_hi": ranges[1][high]}


def summarise(matched, coverage):
    all_scores = base.metrics(matched, METHODS, "all")
    totals = defaultdict(float)
    for a, actual, _ in matched:
        totals[a.cell.entity] += abs(actual)
    biggest = min(totals, key=lambda k: (-totals[k], k))
    subsets = {"ages_1_2": lambda a: a.cell.age <= 2, "ages_3_4": lambda a: 3 <= a.cell.age <= 4,
               "ages_5_6": lambda a: a.cell.age >= 5, "omit_largest_actual_cash_entity": lambda a: a.cell.entity != biggest}
    scores = all_scores + [row for name, allow in subsets.items()
                           for row in base.metrics([r for r in matched if allow(r[0])], METHODS, name)]
    by_model = {r["model"]: r for r in all_scores}
    bridges = []
    for model in RAW:
        original, adjusted = by_model[model], by_model[PAIRED[model]]
        d = original["abs_actual_cash"]
        prior, later = original["signed_error"] / d, adjusted["signed_error"] / d
        gain, cost = abs(prior) - abs(later), adjusted["wape"] - original["wape"]
        if original["negative_forecast_increments"] != adjusted["negative_forecast_increments"]:
            raise ValueError("Sign preservation failed")
        bridges.append({"model": model, "unadjusted_signed_bias": prior, "calibrated_signed_bias": later,
                        "absolute_bias_gain": gain, "wape_cost": cost,
                        "cash_adjustment": adjusted["expected_cash"] - original["expected_cash"],
                        "local_screen": (gain >= MIN_BIAS_GAIN and cost <= MAX_WAPE_COST
                                         and coverage["matched_abs_share"] >= MIN_COVERAGE),
                        **conditional_sensitivity(matched, model)})
    return scores, bridges


def analyse(cells):
    visible = base.cut(cells, base.FINAL)
    chosen, multipliers, grid, candidates, history = fit_factors(visible)
    last, fits, audit = base.forecast(visible, base.FINAL, {chosen: (base.BASE,)})
    paired, coverage = base.assessment(cells, base.FINAL, last, fits, chosen)
    matched = [(a, paid, apply_factors(values, multipliers)) for a, paid, values in paired]
    scores, bridges = summarise(matched, coverage)
    return {"factor_history": history, "pre_final_grid": candidates, "fixed_holdout": scores, "bias_bridge": bridges,
            "coverage": [coverage], "training_support": [audit]}, chosen, multipliers, grid


def report(tables, chosen):
    rows = [r for r in tables["fixed_holdout"] if r["cohort"] == "all"]
    cv = tables["coverage"][0]
    text = ["# Other liability (occurrence): signed cash calibration", "",
            f"The earlier folds selected **{chosen}**. All multipliers are frozen from cash observed through 2007.",
            f"The previously unscored 2008 line holdout has **{cv['matched']}** matched ages 1–6 origins "
            f"out of {cv['all_observed_within_ages']} with actual cash, covering {cv['matched_abs_share']:.2%} "
            "of absolute observed cash. Earlier periods use retrospective date masks.", "",
            "| Method | Matched net paid | Forecast net paid | Signed forecast bias | WAPE |",
            "|---|---:|---:|---:|---:|"]
    for r in rows:
        text.append(f"| {r['model']} | {r['actual_cash']:,.0f} | {r['expected_cash']:,.1f} | "
                    f"{r['signed_error']/r['abs_actual_cash']:+.2%} | {r['wape']:.2%} |")
    text += ["", "Signed bias and WAPE divide by the same absolute actual cash. Forecast and outcome amounts are in source units.",
              "", "| Calibration | Less absolute bias | Higher WAPE | Local screen |",
              "|---|---:|---:|---|"]
    for r in tables["bias_bridge"]:
        text.append(f"| {r['model']} | {100*r['absolute_bias_gain']:+.3f} pp | {100*r['wape_cost']:+.3f} pp | "
                    f"{'passes this test only' if r['local_screen'] else 'does not pass'} |")
    text += ["", "Open `factor_history.csv` for the three usable calibration years and `bias_bridge.csv` for paired fixed-model insurer-cluster ranges.",
              "The age detail and largest-entity removal are score-only, with no new calibration.", "",
              "No predictions or negative recoveries were clipped. A local screen is not production approval, "
              "an ultimate reserve or evidence that these multipliers transfer to malpractice.", "",
              f"[CAS public Schedule P release, compiled for CAS by S&P Global Market Intelligence]({base.SOURCE})."]
    return ("\n".join(text) + "\n").encode()


def run(source, out):
    with threadpool_limits(limits=1):
        tables, chosen, multipliers, grid = analyse(base.parse_paid(read_source(source)))
    outputs = {f"{name}.csv": csv_bytes(rows) for name, rows in tables.items()}
    outputs["REPORT.md"] = report(tables, chosen)
    code = [Path(__file__), Path(base.__file__), Path(__file__).with_name("__main__.py"), Path(__file__).with_name("core.py")]
    manifest = {"schema": "gi-paid-aggregate-calibration-v1", "source": URL, "source_sha256": SHA, "source_bytes": SIZE,
                "release": "CAS December 2025 other liability occurrence", "source_unit": SOURCE_UNIT,
                "source_credit": "S&P Global Market Intelligence for CAS public Schedule P",
                "prior_valuations": base.TUNING, "calibration_cash_years": [t + 1 for t in base.TUNING],
                "fixed_valuation": base.FINAL, "frozen_cash_year": base.FINAL + 1,
                "code_sha256": hashlib.sha256(b"\x00".join(p.read_bytes() for p in code)).hexdigest(),
                "opening_ages": list(base.OPEN_AGES), "selected_shape": chosen, "grid_earlier_wape": grid,
                "calibration_rule": "median of three pre-final actual/forecast signed net cash ratios; positive only",
                "frozen_multiplier": multipliers, "features": base.FEATURES,
                "min_absolute_cash_coverage": MIN_COVERAGE, "min_absolute_bias_gain": MIN_BIAS_GAIN,
                "max_wape_cost": MAX_WAPE_COST, "bootstrap_draws": DRAWS, "bootstrap_seed": SEED,
                "software": {p: version(p) for p in ("numpy", "scikit-learn", "threadpoolctl")}}
    outputs["run_manifest.json"] = json_bytes(manifest)
    dest = out / "paid_aggregate_calibration" / hashlib.sha256(outputs["run_manifest.json"]).hexdigest()
    immutable_write(dest, outputs)
    return dest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Original CAS other liability CSV; omit to download directly.")
    parser.add_argument("--out", type=Path, default=Path("runs/reserving"))
    args = parser.parse_args(argv)
    try:
        result = run(args.input, args.out)
    except (ValueError, OSError) as exc:
        print(f"Paid cash calibration stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Paid cash calibration: {result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
