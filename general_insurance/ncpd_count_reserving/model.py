"""Visible-only paid CL, PPCI and reporting-period PPCF research forecasts."""
from collections import defaultdict
from dataclasses import dataclass
from math import fsum, isfinite, prod

CUTOFFS = tuple(range(2019, 2024))
ENDPOINT = 7
MIN_ORIGINS = 3
MODELS = ("paid_cl", "ppci", "ppcf_period_proxy")


@dataclass(frozen=True)
class Cum:
    paid: float
    reports: int
    closures: int


def cumulative(visible):
    by_origin = defaultdict(dict)
    for (origin, age), flow in visible.items():
        if origin != flow.origin or age != flow.age:
            raise ValueError("Flow key does not match its accident and reporting years")
        by_origin[origin][age] = flow
    result = {}
    for origin, grid in sorted(by_origin.items()):
        ages = list(range(1, max(grid) + 1))
        if set(grid) != set(ages):
            raise ValueError(f"Gap in visible origin {origin}; no missing increments filled")
        result[origin] = {}
        prior = Cum(0., 0, 0)
        for age in ages:
            step = grid[age]
            prior = Cum(fsum((prior.paid, step.paid)),
                        prior.reports + step.new_reports, prior.closures + step.finalisations)
            result[origin][age] = prior
    return result


def fit_factors(cum, endpoint, *, measures=("paid", "reports")):
    selected = {measure: {} for measure in measures}
    audit = []
    for measure in selected:
        for age in range(1, endpoint):
            pairs = [(getattr(g[age], measure), getattr(g[age + 1], measure))
                     for g in cum.values() if age in g and age + 1 in g]
            eligible = [(opening, closing) for opening, closing in pairs if opening > 0]
            total_open, total_close = (fsum(pair[i] for pair in eligible) for i in (0, 1))
            factor = total_close / total_open if total_open else None
            good = (len(eligible) >= MIN_ORIGINS and factor is not None and isfinite(factor)
                    and (factor > 0 if measure == "paid" else factor >= 1))
            if good:
                selected[measure][age] = factor
            audit.append({"measure": measure, "from_age": age, "visible_pairs": len(pairs),
                          "eligible_pairs": len(eligible), "nonpositive_opening": len(pairs) - len(eligible),
                          "signed_decrements_retained": sum(closing < opening for opening, closing in eligible),
                          "opening": total_open, "closing": total_close, "factor": factor, "accepted": good})
    return selected, audit


def final_report_proxy(cum, factors, endpoint):
    finite = {}
    for origin, grid in sorted(cum.items()):
        age = max(grid)
        current = grid[age].reports
        transitions = range(age, endpoint)
        if current > 0 and all(a in factors for a in transitions):
            finite[origin] = current * prod(factors[a] for a in transitions)
    return finite


def fit_rates(visible, cum, finite, endpoint):
    ppci, ppcf, shape = {}, {}, {}
    audit = []
    mature = [grid[endpoint] for grid in cum.values()
              if endpoint in grid and grid[endpoint].reports > 0]
    mature_reports = sum(c.reports for c in mature)
    mature_closures = sum(c.closures for c in mature)
    maturity_ratio = mature_closures / mature_reports if len(mature) >= MIN_ORIGINS else None
    for age in range(1, endpoint + 1):
        usable = [(origin, current) for (origin, a), current in visible.items()
                  if a == age and origin in finite]
        denominator = fsum(finite[origin] for origin, _ in usable)
        closure_sum = sum(current.finalisations for _, current in usable)
        cash = fsum(current.paid for _, current in usable)
        candidate = len(usable) >= MIN_ORIGINS and denominator > 0
        include_closure = candidate and closure_sum > 0
        if candidate:
            ppci[age] = cash / denominator
        if include_closure:
            ppcf[age], shape[age] = cash / closure_sum, closure_sum / denominator
        audit.append({"age": age, "eligible_origins": len(usable), "cash_sum": cash,
                      "fitted_finite_reports_sum": denominator, "published_finalisations_sum": closure_sum,
                      "cash_on_zero_finalisation_cells": fsum(c.paid for _, c in usable if c.finalisations == 0),
                      "negative_cash_cells_retained": sum(c.paid < 0 for _, c in usable),
                      "ppci_nominal_cash_per_finite_report": ppci.get(age),
                      "ppcf_nominal_cash_per_published_finalisation": ppcf.get(age),
                      "ppcf_unanchored_age_weight": shape.get(age)})
    return ppci, ppcf, shape, maturity_ratio, audit, {
        "mature_origins": len(mature), "mature_published_reports": mature_reports,
        "mature_finalisations": mature_closures, "maturity_finalisations_per_report": maturity_ratio,
    }


def _fit_predict(visible, endpoint):
    cum = cumulative(visible)
    factors, factor_audit = fit_factors(cum, endpoint)
    # Retain the count at the benchmark maturity, never a later observed count.
    prefix = {origin: {age: c for age, c in g.items() if age <= endpoint} for origin, g in cum.items()}
    finite = final_report_proxy(prefix, factors["reports"], endpoint)
    ppci, ppcf, shape, matured, rates_audit, maturity_audit = fit_rates(visible, prefix, finite, endpoint)
    preds, exclusions = [], []
    for origin, grid in sorted(prefix.items()):
        age = max(grid)
        if age >= endpoint:
            continue
        latest = grid[age]
        future_ages = list(range(age + 1, endpoint + 1))
        steps = {}
        if latest.paid > 0 and all(j in factors["paid"] for j in range(age, endpoint)):
            p = latest.paid
            cash = []
            for j in range(age, endpoint):
                next_total = p * factors["paid"][j]
                cash.append(next_total - p)
                p = next_total
            steps["paid_cl"] = (cash, ())
        else:
            exclusions.append({"origin": origin, "model": "paid_cl",
                               "reason": "nonpositive current cash or unsupported factors"})
        reports = finite.get(origin)
        if reports is not None and all(j in ppci for j in future_ages):
            steps["ppci"] = ([reports * ppci[j] for j in future_ages], ())
        else:
            exclusions.append({"origin": origin, "model": "ppci",
                               "reason": "unsupported report development or per-report cash rates"})
        remaining = None if matured is None or reports is None else reports * matured - latest.closures
        if remaining is not None and remaining > 0 and all(j in shape for j in future_ages):
            total = fsum(shape[j] for j in future_ages)
            count = [remaining * shape[j] / total for j in future_ages]
            steps["ppcf_period_proxy"] = ([n * ppcf[j] for n, j in zip(count, future_ages)], count)
        else:
            reason = ("nonpositive expected remaining reporting-period finalisations"
                      if remaining is not None and remaining <= 0 else
                      "unsupported maturity ratio, count development or finalisation severity")
            exclusions.append({"origin": origin, "model": "ppcf_period_proxy", "reason": reason})
        for method, (cash, closures) in steps.items():
            preds.append({"origin": origin, "observed_age": age, "model": method,
                          "visible_cumulative_paid": latest.paid, "visible_cumulative_reports": latest.reports,
                          "visible_cumulative_finalisations": latest.closures, "finite_reports_projected": reports,
                          "ppcf_remaining_finalisations": remaining if closures else None,
                          "ppcf_next_period_finalisations": closures[0] if closures else None,
                          "next_year_cash": cash[0], f"cash_to_age{endpoint}": fsum(cash)})
    return preds, exclusions, factor_audit, rates_audit, maturity_audit


def _score(preds, future, endpoint):
    scored, unavailable = [], []
    for pred in preds:
        origin, age = pred["origin"], pred["observed_age"]
        for target, ages in (("next_year_cash", [age + 1]),
                             (f"cash_to_age{endpoint}", list(range(age + 1, endpoint + 1)))):
            row = {"origin": origin, "observed_age": age, "target": target, "model": pred["model"]}
            if not all((origin, j) in future for j in ages):
                unavailable.append(dict(row, reason="missing future observed cash for finite endpoint"))
                continue
            actual = fsum(future[origin, j].paid for j in ages)
            scored.append(dict(row, estimate=pred[target], actual=actual, error=pred[target] - actual))
    return scored, unavailable


def metrics(scored, *, omit_largest=False):
    by_row = defaultdict(dict)
    for row in scored:
        by_row[row["target"], row["origin"]][row["model"]] = row
    groups = [
        ("all_three_common", MODELS), ("ppci_vs_cl", ("paid_cl", "ppci")),
        ("ppcf_vs_cl", ("paid_cl", "ppcf_period_proxy")),
    ]
    for label, models in groups:
        data = defaultdict(list)
        for (target, origin), rows in sorted(by_row.items()):
            if set(models) <= rows.keys():
                if len({rows[method]["actual"] for method in models}) != 1:
                    raise ValueError("Matched model rows disagree on actual")
                for method in models:
                    data[target, method].append(rows[method])
        for (target, method), selection in sorted(data.items()):
            largest = ""
            if omit_largest:
                if len(selection) < 2:
                    continue
                # Score-only sensitivity; choose this same origin for all
                # methods in the pair, never use it to alter trained forecasts.
                largest = max(selection, key=lambda r: (abs(r["actual"]), -r["origin"]))["origin"]
                selection = [r for r in selection if r["origin"] != largest]
            denominator = fsum(abs(row["actual"]) for row in selection)
            absolute = fsum(abs(row["error"]) for row in selection)
            yield {"comparison": label, "target": target, "model": method,
                   "omitted_largest_actual_origin": largest, "matched_origins": len(selection),
                   "matched_actual_sum": fsum(r["actual"] for r in selection),
                   "abs_actual_sum": denominator, "abs_error_sum": absolute,
                   "bias_total": fsum(r["error"] for r in selection),
                   "wape": absolute / denominator if denominator else None}


def fold(flows, cutoff, endpoint=ENDPOINT):
    # Score receives the held-out set only after the entire fit and prediction.
    visible = {k: row for k, row in flows.items() if row.period <= cutoff}
    future = {k: row for k, row in flows.items() if row.period > cutoff}
    preds, exclusions, factors, rates, matured = _fit_predict(visible, endpoint)
    scored, unavailable = _score(preds, future, endpoint)
    return {"forecast": preds, "exclusions": exclusions, "factor_audit": factors,
            "rate_audit": rates, "closure_maturity": [matured], "holdout": scored,
            "target_missing": unavailable, "metrics": list(metrics(scored)),
            "metrics_without_largest_actual_origin": list(metrics(scored, omit_largest=True))}
