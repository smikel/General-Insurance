"""Rolling, finite-horizon comparison with visible-only fitting and paired outcomes."""
import math
import random
from collections import defaultdict

from .core import RECTANGLE, fit, matched_metrics
from .pce import pce_predictions

CUTOFFS = tuple(range(2004, 2008))
ENDPOINT = 7
BOOTSTRAP_DRAWS = 399
BOOTSTRAP_SEED = 314159


def rolling_freeze(grouped, cutoff):
    """Fit eligibility depends on the expected shape and observed cells up to cutoff only."""
    expected = {(origin, lag) for origin, lag in RECTANGLE if origin + lag - 1 <= cutoff}
    training, withheld, audit = {}, {}, []
    for entity, grid in sorted(grouped.items()):
        visible = {key: value for key, value in sorted(grid.items()) if value.calendar <= cutoff}
        future = {key: value for key, value in grid.items() if value.calendar > cutoff}
        complete = visible.keys() == expected
        audit.append({"entity": entity, "visible_cells": len(visible), "expected_visible": len(expected),
                      "eligible_to_fit": complete, "withheld_cells": len(future),
                      "exclusion": "" if complete else "incomplete as-of triangle"})
        if complete:
            training[entity] = visible
            withheld[entity] = future
    return training, withheld, audit


def rolling_scores(indications, withheld):
    scores, exclusions = [], []
    for row in indications:
        if row.age >= row.endpoint:
            continue
        grid = withheld[row.entity]
        measure = row.model.split("_")[0]
        endpoint = grid.get((row.year, row.endpoint))
        next_cell = grid.get((row.year, row.age + 1))
        targets = [(f"age{row.endpoint}_unpaid_proxy_{measure}", row.projected() - row.paid,
                    endpoint, measure, row.paid),
                   ("next_year_cash_paid" if measure == "paid" else "next_year_reported_emergence",
                    row.next_emergence(), next_cell, measure, row.latest)]
        if measure == "reported":
            targets.append((f"age{row.endpoint}_unpaid_proxy_paid", row.projected() - row.paid,
                            endpoint, "paid", row.paid))
        for target, predicted, actual, attribute, offset in targets:
            key = {"entity": row.entity, "origin": row.year, "lag_at_cutoff": row.age,
                   "model": row.model, "target": target}
            if actual is None:
                exclusions.append({**key, "reason": "missing withheld target cell"})
                continue
            observed = getattr(actual, attribute) - offset
            scores.append({**key, "projected": predicted, "actual": observed,
                           "error": predicted - observed, "actual_calendar": actual.calendar})
    return scores, exclusions


def paired_changes(scores, *, draws=BOOTSTRAP_DRAWS):
    """Conditional paired WAPE difference; resample entities within each fold, not rows."""
    if draws < 1:
        raise ValueError("Paired bootstrap requires at least one draw")
    by_row = defaultdict(dict)
    for row in scores:
        by_row[row["target"], row["entity"], row["origin"]][row["model"]] = row
    by_entity = defaultdict(lambda: defaultdict(list))
    for (target, entity, _), models in sorted(by_row.items()):
        for reference, alternative in (("paid_cl", "paid_bf"), ("reported_cl", "reported_bf"),
                                       ("paid_cl", "paid_pce")):
            if not {reference, alternative} <= models.keys():
                continue
            cl, challenger = models[reference], models[alternative]
            if cl["actual"] != challenger["actual"]:
                raise ValueError("Models on a paired row have different actual outcomes")
            by_entity[(target, alternative + "_minus_cl")][entity].append(
                (abs(challenger["error"]) - abs(cl["error"]), abs(cl["actual"])))
    out = []
    for (target, comparison), entities in sorted(by_entity.items()):
        pairs = [tuple(math.fsum(x[i] for x in values) for i in (0, 1))
                 for values in entities.values()]
        denominator = math.fsum(x[1] for x in pairs)
        delta = math.fsum(x[0] for x in pairs) / denominator if denominator else None
        rng = random.Random(BOOTSTRAP_SEED)
        trials = []
        if len(pairs) >= 2 and denominator:
            for _ in range(draws):
                sample = rng.choices(pairs, k=len(pairs))
                scale = math.fsum(x[1] for x in sample)
                if scale:
                    trials.append(math.fsum(x[0] for x in sample) / scale)
        trials.sort()
        out.append({"target": target, "comparison": comparison, "matched_entities": len(pairs),
                    "matched_rows": sum(map(len, entities.values())), "wape_delta_alternative_minus_cl": delta,
                    "bootstrap_p025": trials[int(.025 * (len(trials) - 1))] if trials else None,
                    "bootstrap_p975": trials[int(.975 * (len(trials) - 1))] if trials else None,
                    "bootstrap_valid_draws": len(trials)})
    return out


def rolling_fold(grouped, cutoff, *, draws=BOOTSTRAP_DRAWS, enable_pce=False):
    training, withheld, population = rolling_freeze(grouped, cutoff)
    indications, factors, priors, method_exclusions, _ = fit(
        training, endpoint=ENDPOINT, as_of=f"{cutoff}-12-31", pool_mature=True)
    forecastable = [x for x in indications if x.age < ENDPOINT]
    scores, target_exclusions = rolling_scores(forecastable, withheld)
    extra = {}
    if enable_pce:
        pce_scores, pce_exclusions, pce_target_exclusions, pce_factors, pce_audit, pce_forecasts = (
            pce_predictions(training, withheld, ENDPOINT))
        scores.extend(pce_scores)
        method_exclusions.extend(pce_exclusions)
        target_exclusions.extend(pce_target_exclusions)
        extra = {"pce_factor_diagnostics": pce_factors, "pce_case_diagnostics": pce_audit,
                 "pce_forecasts": pce_forecasts}
    return {
        "folds": [{"observed_entities": len(population), "eligible_as_of_entities": len(training),
                   "ineligible_as_of_entities": len(population) - len(training),
                   "fit_cells": sum(map(len, training.values())),
                   "immature_method_indications": len(forecastable) + len(extra.get("pce_forecasts", ())), "scored_method_targets": len(scores),
                   "method_exclusions": len(method_exclusions), "target_exclusions": len(target_exclusions)}],
        "population": population, "factor_diagnostics": factors, "peer_priors": priors,
        "method_exclusions": method_exclusions, "target_exclusions": target_exclusions,
        "holdout_predictions": scores, "matched_metrics": matched_metrics(scores),
        "paired_wape_sensitivity": paired_changes(scores, draws=draws),
        **extra,
    }
