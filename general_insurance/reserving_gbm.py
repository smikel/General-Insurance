"""Run the optional, frozen paid-development GBM on the rolling CAS benchmark."""
from __future__ import annotations

import argparse
import hashlib
import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .reserving import __main__ as runner
from .reserving.core import RELEASE, SHA, SOURCE_UNIT, URL, digest, fit, parse
from .reserving.rolling import (BOOTSTRAP_DRAWS, BOOTSTRAP_SEED, CUTOFFS, ENDPOINT,
                                 rolling_freeze, rolling_scores)

AGE7 = f"age{ENDPOINT}_unpaid_proxy_paid"
NEXT = "next_year_cash_paid"
TARGETS = (AGE7, NEXT)
MODELS = ("paid_cl", "paid_bf", "gbm_in_portfolio", "gbm_held_entity")
FEATURES = ("development_age", "net_paid_at_anchor_over_anchor_premium",
            "prior_paid_movement_over_anchor_premium", "log1p_anchor_premium")
GROUPS = 5
MIN_ANCHORS, MIN_ENTITIES = 100, 10
CONFIG = {
    "loss": "absolute_error",
    "learning_rate": 0.06,
    "max_iter": 60,
    "max_leaf_nodes": 4,
    "max_depth": 2,
    "min_samples_leaf": 30,
    "l2_regularization": 1.0,
    "max_bins": 64,
    "early_stopping": False,
    "random_state": 20412,
}


@dataclass(frozen=True)
class Observation:
    entity: str
    origin: int
    age: int
    calendar: int
    premium: float
    x: tuple[float, ...]
    target_calendar: int | None = None
    signed_cash: float | None = None


def group_for(entity):
    """Stable group holdout independent of the values in the data."""
    return int.from_bytes(hashlib.sha256(entity.encode()).digest()[:8], "big") % GROUPS


def target_age(target, age):
    if target == AGE7:
        return ENDPOINT
    if target == NEXT:
        return age + 1
    raise ValueError("Unsupported GBM target")


def observation(entity, grid, cell, later=None):
    prior = grid.get((cell.year, cell.lag - 1))
    if cell.premium <= 0 or (cell.lag > 1 and prior is None):
        return None
    movement = cell.paid - prior.paid if prior is not None else 0.0
    # The values and scale always come from the anchor or earlier. The later
    # cell, when supplied, contributes its signed paid movement as label only.
    prior_scaled = movement / cell.premium
    x = (float(cell.lag), cell.paid / cell.premium, prior_scaled, math.log1p(cell.premium))
    if not all(map(math.isfinite, x)):
        return None
    return Observation(entity, cell.year, cell.lag, cell.calendar, cell.premium, x,
                       later.calendar if later is not None else None,
                       later.paid - cell.paid if later is not None else None)


def visible_rows(training, cutoff, target):
    labels, live = [], []
    for entity, original in sorted(training.items()):
        # Reapply the date barrier; this helper cannot see labels just because
        # someone called it with a rectangular rather than masked triangle.
        grid = {k: c for k, c in original.items() if c.calendar <= cutoff}
        for _, cell in sorted(grid.items()):
            if not 1 <= cell.lag < ENDPOINT:
                continue
            if cell.calendar == cutoff:
                row = observation(entity, grid, cell)
                if row is not None:
                    live.append(row)
            later = grid.get((cell.year, target_age(target, cell.lag)))
            if later is not None:
                row = observation(entity, grid, cell, later)
                if row is not None and math.isfinite(row.signed_cash / row.premium):
                    labels.append(row)
    return labels, live


def train_gbm(labels, live):
    from sklearn.ensemble import HistGradientBoostingRegressor
    from threadpoolctl import threadpool_limits

    model = HistGradientBoostingRegressor(**CONFIG)
    with threadpool_limits(limits=1):
        model.fit([r.x for r in labels], [r.signed_cash / r.premium for r in labels],
                  sample_weight=[math.sqrt(r.premium) for r in labels])
        return model.predict([r.x for r in live])


def gbm_forecasts(training, cutoff):
    forecasts, support = {}, []
    for target in TARGETS:
        train, live = visible_rows(training, cutoff, target)
        for excluded in (None, *range(GROUPS)):
            method = "gbm_in_portfolio" if excluded is None else "gbm_held_entity"
            labels = [r for r in train if excluded is None or group_for(r.entity) != excluded]
            to_score = [r for r in live if excluded is None or group_for(r.entity) == excluded]
            n_entities = len({r.entity for r in labels})
            origins = sorted({r.origin for r in labels})
            status = ("no_visible_forecast_anchors" if not to_score else
                      "insufficient_training_support" if len(labels) < MIN_ANCHORS or n_entities < MIN_ENTITIES else
                      "fit")
            lag_counts = Counter(r.age for r in labels)
            support.append({"target": target, "model": method, "held_group": excluded,
                            "training_anchors": len(labels), "training_entities": n_entities,
                            "training_ay_count": len(origins), "training_origins": ";".join(map(str, origins)),
                            "last_training_label_calendar": max((r.target_calendar for r in labels), default=None),
                            "negative_training_cash": sum(r.signed_cash < 0 for r in labels),
                            "forecast_anchors": len(to_score), "status": status,
                            **{f"train_age_{a}": lag_counts[a] for a in range(1, ENDPOINT)}})
            if status != "fit":
                continue
            for row, fitted in zip(to_score, train_gbm(labels, to_score), strict=True):
                amount = float(fitted) * row.premium
                if not math.isfinite(amount):
                    raise ValueError("GBM returned non-finite predicted paid movement")
                key = (target, row.entity, row.origin, method)
                forecasts[key] = {"lag_at_cutoff": row.age, "projected": amount,
                                  "holdout_entity_bucket": excluded}
    return forecasts, support


def metrics_and_pairs(cohort, *, draws=BOOTSTRAP_DRAWS):
    metrics, intervals = [], []
    for target in TARGETS:
        matched = [models for (candidate, _, _), models in cohort.items() if candidate == target]
        if not matched:
            continue
        scale = math.fsum(abs(r["paid_cl"]["actual"]) for r in matched)
        for method in MODELS:
            rows = [m[method] for m in matched]
            absolute = math.fsum(abs(r["error"]) for r in rows)
            signed = math.fsum(r["error"] for r in rows)
            metrics.append({"target": target, "model": method, "matched_n": len(rows),
                            "matched_entities": len({r["entity"] for r in rows}),
                            "negative_actual_rows": sum(r["actual"] < 0 for r in rows),
                            "negative_forecast_rows": sum(r["projected"] < 0 for r in rows),
                            "abs_actual_total": scale, "actual_total": math.fsum(r["actual"] for r in rows),
                            "projected_total": math.fsum(r["projected"] for r in rows),
                            "bias_total": signed, "bias_over_abs_actual": signed / scale if scale else None,
                            "absolute_error": absolute, "wape": absolute / scale if scale else None})
            if method not in MODELS[2:]:
                continue
            entities = defaultdict(list)
            for versions in matched:
                cl, gbm = versions["paid_cl"], versions[method]
                entities[cl["entity"]].append((abs(gbm["error"]) - abs(cl["error"]), abs(cl["actual"])))
            pairs = [(math.fsum(x[0] for x in rows), math.fsum(x[1] for x in rows))
                     for _, rows in sorted(entities.items())]
            trials = []
            rng = random.Random(BOOTSTRAP_SEED)
            if scale and len(pairs) >= 2:
                for _ in range(draws):
                    sample = rng.choices(pairs, k=len(pairs))
                    denominator = math.fsum(x[1] for x in sample)
                    if denominator:
                        trials.append(math.fsum(x[0] for x in sample) / denominator)
            trials.sort()
            intervals.append({"target": target, "model": method, "reference": "paid_cl",
                              "wape_delta_gbm_minus_cl": math.fsum(x[0] for x in pairs) / scale if scale else None,
                              "matched_entities": len(pairs), "matched_n": len(matched),
                              "bootstrap_p025": trials[int(.025 * (len(trials) - 1))] if trials else None,
                              "bootstrap_p975": trials[int(.975 * (len(trials) - 1))] if trials else None,
                              "bootstrap_valid_draws": len(trials)})
    return metrics, intervals


def compare_cutoff(grouped, cutoff, *, draws=BOOTSTRAP_DRAWS):
    visible, withheld, _ = rolling_freeze(grouped, cutoff)
    # Forecast both GBM variants without passing (or reading) the withheld map.
    gbm, support = gbm_forecasts(visible, cutoff)
    indications, _, _, _, _ = fit(
        visible, endpoint=ENDPOINT, as_of=f"{cutoff}-12-31", pool_mature=True)
    baseline, _ = rolling_scores(indications, withheld)
    pairs = defaultdict(dict)
    for row in baseline:
        if row["model"] in MODELS[:2] and row["target"] in TARGETS:
            pairs[row["target"], row["entity"], row["origin"]][row["model"]] = row
    cohorts, coverage = {}, Counter()
    for key, versions in sorted(pairs.items()):
        target, entity, origin = key
        if not all(method in versions for method in MODELS[:2]):
            continue
        cl, bf = versions["paid_cl"], versions["paid_bf"]
        if (cl["actual"], cl["actual_calendar"], cl["lag_at_cutoff"]) != (
                bf["actual"], bf["actual_calendar"], bf["lag_at_cutoff"]):
            raise ValueError("Unreconciled baseline holdout row")
        coverage[target, "paired_cl_bf_rows"] += 1
        for method in MODELS[2:]:
            estimate = gbm.get((*key, method))
            if estimate is None:
                coverage[target, f"missing_{method}"] += 1
                continue
            if estimate["lag_at_cutoff"] != cl["lag_at_cutoff"]:
                raise ValueError("GBM age does not match the baseline holdout")
            versions[method] = {**cl, **estimate, "model": method,
                                "error": estimate["projected"] - cl["actual"]}
        if all(method in versions for method in MODELS):
            cohorts[key] = versions
    metrics, intervals = metrics_and_pairs(cohorts, draws=draws)
    records = [{"target": target, "paired_cl_bf_rows": coverage[target, "paired_cl_bf_rows"],
                "missing_gbm_in_portfolio": coverage[target, "missing_gbm_in_portfolio"],
                "missing_gbm_held_entity": coverage[target, "missing_gbm_held_entity"],
                "matched_all_rows": sum(key[0] == target for key in cohorts)} for target in TARGETS]
    return {"train_support": support, "matched_metrics": metrics, "coverage": records,
            "holdout_predictions": [{**versions[m], "holdout_entity_bucket":
                                     versions[m].get("holdout_entity_bucket")}
                                    for versions in cohorts.values() for m in MODELS],
            "paired_wape_sensitivity": intervals}


def code_digest():
    package = Path(__file__).with_name("reserving")
    return digest(Path(__file__).read_bytes() + (package / "core.py").read_bytes()
                  + (package / "rolling.py").read_bytes())


def run(input_file, output_dir):
    import numpy
    import sklearn

    raw = runner.source_bytes(input_file)
    grouped = parse(raw)
    tables = defaultdict(list)
    for cutoff in CUTOFFS:
        for name, rows in compare_cutoff(grouped, cutoff).items():
            tables[name].extend({"cutoff": f"{cutoff}-12-31", **r} for r in rows)
    if (len(tables["coverage"]) != len(CUTOFFS) * len(TARGETS)
            or not all(r["matched_all_rows"] for r in tables["coverage"])):
        raise ValueError("At least one target at a cutoff has no four-method shared support")
    manifest = {
        "schema": "gi-reserving-paid-gbm-v1", "code_sha256": code_digest(),
        "source_sha256": SHA, "source_uri": URL, "source_release": RELEASE,
        "source_unit": SOURCE_UNIT, "source_bytes": len(raw),
        "cutoffs": CUTOFFS, "fixed_endpoint_lag": ENDPOINT, "targets": TARGETS,
        "settings": CONFIG, "features": FEATURES, "sample_weight": "sqrt(anchor_net_earned_premium)",
        "label": "signed future paid movement divided by visible anchor premium; no cash floor or clipping",
        "training": "target and anchor cells calendar <= cutoff; no reported, future premium, or calendar feature",
        "tests": "paid CL + paid BF + in-portfolio GBM + held-entity GBM on identical entity/origin/target",
        "entity_holdout": f"fixed SHA256-derived {GROUPS} groups; paid CL/BF retain own entity history",
        "bootstrap": "paired fixed-fit entity resampling within cutoff; not reserve uncertainty",
        "bootstrap_draws": BOOTSTRAP_DRAWS, "bootstrap_seed": BOOTSTRAP_SEED,
        "min_training_anchors": MIN_ANCHORS, "min_training_entities": MIN_ENTITIES,
        "dependencies": {"scikit_learn": sklearn.__version__, "numpy": numpy.__version__},
        "use_limit": "one retrospective selected US commercial-auto release; neither an as-reported vintage nor true ultimate",
    }
    manifest_bytes = runner.json_bytes(manifest)
    outputs = {name + ".csv": runner.csv_bytes(rows) for name, rows in tables.items()}
    outputs["run_manifest.json"] = manifest_bytes
    destination = output_dir / "gbm" / digest(manifest_bytes)
    runner.immutable_write(destination, outputs)
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="local unchanged CAS Commercial Auto CSV")
    parser.add_argument("--out", required=True, type=Path, help="directory for the immutable GBM research run")
    args = parser.parse_args(argv)
    try:
        output = run(args.input, args.out)
    except ImportError:
        parser.exit(2, "This challenger needs the pinned retail modelling dependencies.\n")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    print("GBM comparison written to", output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
