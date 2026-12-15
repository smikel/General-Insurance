"""Prespecified calendar-window candidates and strictly nested paid selection."""
import math
from collections import defaultdict

from general_insurance.reserving.core import RECTANGLE

RULES = ("all_history", "latest_5", "half_life_3", "latest_3")
CUTOFFS = tuple(range(2004, 2008))
ENDPOINT = 7
PRIMARY = "next_year_paid"
SECONDARY = "unpaid_to_age7"
MIN_DATES = 3
MIN_TRAINING_FOLDS = 3
MIN_MATCHED_GROUPS = 30
MIN_COVERAGE = 0.90
MIN_GAIN = 0.01
BIAS_TOLERANCE = 0.02
NEAR_TIE = 0.0025


def age_bucket(age):
    return ("ages_1_2" if age <= 2 else "ages_3_4" if age <= 4 else "ages_5_6")


def filter_visible(grids, cutoff):
    required = {key for key in RECTANGLE if key[1] <= ENDPOINT and sum(key) - 1 <= cutoff}
    eligible, exclusions = {}, []
    for entity, grid in sorted(grids.items()):
        visible = {key: c for key, c in grid.items() if c.calendar <= cutoff and c.lag <= ENDPOINT}
        if visible.keys() != required:
            exclusions.append({"entity": entity, "visible_cells": len(visible), "expected_cells": len(required),
                               "reason": "incomplete visible age-7 input"})
        else:
            eligible[entity] = visible
    return eligible, exclusions


def select_link(pairs, rule, cutoff):
    """Pairs are (closing calendar, opening paid, closing paid); opening > 0 only."""
    usable = sorted((period, left, right) for period, left, right in pairs
                    if period <= cutoff and left > 0)
    if rule == "latest_3":
        usable = usable[-3:]
    elif rule == "latest_5":
        usable = usable[-5:]
    elif rule not in RULES:
        raise ValueError("Unknown assumption candidate")
    weights = [2 ** (-(cutoff - period) / 3) if rule == "half_life_3" else 1.
               for period, _, _ in usable]
    denominator = math.fsum(w * pair[1] for w, pair in zip(weights, usable))
    numerator = math.fsum(w * pair[2] for w, pair in zip(weights, usable))
    volume_weights = [w * pair[1] for w, pair in zip(weights, usable)]
    ess = denominator ** 2 / math.fsum(w*w for w in volume_weights) if denominator else None
    count = len({row[0] for row in usable})
    raw = numerator / denominator if denominator else None
    reason = ("fewer than three positive-opening closing diagonals" if count < MIN_DATES else
              "nonpositive weighted cumulative factor" if raw is None or raw <= 0 else "")
    return {"source_pairs": len(pairs), "included_pairs": len(usable), "closing_diagonal_count": count,
            "first_year": usable[0][0] if usable else None, "last_year": usable[-1][0] if usable else None,
            "closing_years": ";".join(str(row[0]) for row in usable),
            "nonpositive_opening_excluded": sum(p <= cutoff and a <= 0 for p, a, _ in pairs),
            "signed_decreases_included": sum(right < left for _, left, right in usable),
            "volume_effective_n": ess, "weighted_numerator": numerator, "weighted_denominator": denominator,
            "factor": raw, "accepted": not reason, "reason": reason}


def fit(grids, cutoff):
    training, exclusions = filter_visible(grids, cutoff)
    factors, forecast = [], []
    for entity, grid in training.items():
        records = defaultdict(list)
        by_origin = defaultdict(list)
        for (origin, lag), opening in sorted(grid.items()):
            by_origin[origin].append(opening)
            closing = grid.get((origin, lag + 1))
            if closing is not None:
                records[lag].append((closing.calendar, opening.paid, closing.paid))
        for rule in RULES:
            mapping = {}
            for lag in range(1, ENDPOINT):
                audit = select_link(records[lag], rule, cutoff)
                if audit["accepted"]:
                    mapping[lag] = audit["factor"]
                factors.append(dict(entity=entity, rule=rule, lag=lag, **audit))
            for origin, history in sorted(by_origin.items()):
                recent = max(history, key=lambda c: c.lag)
                if recent.lag >= ENDPOINT:
                    continue
                if recent.paid <= 0 or recent.lag not in mapping:
                    continue
                for target, end in ((PRIMARY, recent.lag + 1), (SECONDARY, ENDPOINT)):
                    if any(lag not in mapping for lag in range(recent.lag, end)):
                        continue
                    forecast.append({"entity": entity, "origin": origin, "maturity": recent.lag,
                                     "bucket": age_bucket(recent.lag), "rule": rule, "target": target,
                                     "target_lag": end, "label_calendar": origin + end - 1,
                                     "opening_paid": recent.paid,
                                     "expected_paid": recent.paid *
                                     (math.prod(mapping[j] for j in range(recent.lag, end)) - 1)})
    return {"forecasts": forecast, "factors": factors, "population_exclusions": exclusions,
            "eligible_entities": len(training)}


def score(forecasts, grids, *, observed_through):
    out = []
    for f in forecasts:
        if f["label_calendar"] > observed_through:
            continue
        later = grids[f["entity"]].get((f["origin"], f["target_lag"]))
        if later is None or later.calendar != f["label_calendar"]:
            continue
        actual = later.paid - f["opening_paid"]
        out.append(dict(f, actual_paid=actual, error=f["expected_paid"] - actual))
    return out


def common_tables(rows):
    keyed = defaultdict(dict)
    for r in rows:
        keyed[r["target"], r["entity"], r["origin"]][r["rule"]] = r
    groups, baseline = defaultdict(list), defaultdict(list)
    for (kind, _, _), pool in sorted(keyed.items()):
        anchor = pool.get(RULES[0])
        if anchor is not None:
            for label in ("all", anchor["bucket"]):
                baseline[kind, label].append(anchor)
        if not set(RULES) <= pool.keys():
            continue
        if len({r["actual_paid"] for r in pool.values()}) != 1:
            raise ValueError("Matched rules disagree on the validation outcome")
        for rule, row in pool.items():
            for label in ("all", row["bucket"]):
                groups[kind, label, rule].append(row)
    for (kind, bucket), raw in sorted(baseline.items()):
        raw_abs = math.fsum(abs(r["actual_paid"]) for r in raw)
        for rule in RULES:
            common = groups[kind, bucket, rule]
            exposure = math.fsum(abs(r["actual_paid"]) for r in common)
            error = math.fsum(abs(r["error"]) for r in common)
            bias = math.fsum(r["error"] for r in common)
            yield {"target": kind, "maturity_bucket": bucket, "rule": rule,
                   "matched_groups": len({r["entity"] for r in common}), "matched_rows": len(common),
                   "baseline_rows_before_match": len(raw), "matched_row_coverage": len(common) / len(raw),
                   "matched_abs_cash": exposure, "baseline_abs_cash_before_match": raw_abs,
                   "matched_cash_coverage": exposure / raw_abs if raw_abs else None,
                   "signed_bias": bias, "signed_bias_ratio": bias / exposure if exposure else None,
                   "absolute_error": error, "wape": error / exposure if exposure else None}


def choose_rule(histories, cutoff):
    """No score can enter selection unless its forecast AND truth precede this decision."""
    supported = []
    for vintage, rows in sorted(histories.items()):
        if vintage >= cutoff:
            continue
        eligible_rows = [r for r in rows if r["target"] == PRIMARY
                         and vintage < r["label_calendar"] <= cutoff]
        metrics = {r["rule"]: r for r in common_tables(eligible_rows)
                   if r["target"] == PRIMARY and r["maturity_bucket"] == "all"}
        if set(metrics) != set(RULES):
            continue
        base = metrics[RULES[0]]
        if (base["matched_groups"] >= MIN_MATCHED_GROUPS and base["matched_row_coverage"] >= MIN_COVERAGE
                and (base["matched_cash_coverage"] or 0) >= MIN_COVERAGE and base["wape"] is not None):
            supported.append((vintage, metrics))
    labels = ";".join(str(year) for year, _ in supported)
    status = "too_few_mature_supported_folds"
    method = RULES[0]
    detail = []
    for rule in RULES:
        diff = [m[RULES[0]]["wape"] - m[rule]["wape"] for _, m in supported]
        bias = [abs(m[rule]["signed_bias_ratio"]) - abs(m[RULES[0]]["signed_bias_ratio"]) for _, m in supported]
        gain = math.fsum(diff) / len(diff) if diff else None
        worse = max(bias, default=None)
        wins = sum(v > 0 for v in diff)
        clears = (len(supported) >= MIN_TRAINING_FOLDS and gain >= MIN_GAIN and wins > len(diff)/2
                  and worse <= BIAS_TOLERANCE) if diff else False
        detail.append({"rule": rule, "supported_cutoffs": labels, "fold_count": len(diff),
                       "average_wape_gain_vs_full_history": gain, "strict_better_folds": wins,
                       "worst_absolute_bias_ratio_change": worse, "clears": clears})
    if len(supported) >= MIN_TRAINING_FOLDS:
        options = [r for r in detail if r["clears"]]
        if options:
            best = max(r["average_wape_gain_vs_full_history"] for r in options)
            method = next(r["rule"] for r in options if best - r["average_wape_gain_vs_full_history"] <= NEAR_TIE)
            status = "candidate_recommended_from_past_folds"
        else:
            status = "no_stable_material_improvement"
    return {"outer_cutoff": cutoff, "selected_rule": method, "status": status, "supported_cutoffs": labels,
            "selection_scope": "one rule for paid commercial-auto finite-horizon projections",
            "selection_target": PRIMARY}, detail
