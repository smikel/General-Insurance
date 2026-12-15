"""Post-score accounting for the fixed PUB benchmark. No refit, ranking or correction."""

from collections import defaultdict
from math import fsum, isclose


COMPONENTS = (
    "common_support_shift_aud", "common_mix_shift_aud",
    "within_paid_aud", "within_case_movement_aud", "within_unsplit_aud",
    "weak_history_gap_aud", "no_history_gap_aud", "pooled_less_credibility_aud",
)


def _reconcile(value, target):
    if not isclose(value, target, rel_tol=0.0, abs_tol=0.005):
        raise ValueError("Liability bridge does not reconcile to the original forecast gap")


def _selection(eligible, matched, year):
    """Contrast matched and unmatched named policies without inventing missing loss costs."""
    buckets = defaultdict(lambda: {"matched": [], "unmatched": []})
    for key, pair in eligible.items():
        uw, _, band, _ = key
        if uw == year:
            buckets[band]["matched" if key in matched else "unmatched"].append(pair)
    output = {}
    for band, parts in sorted(buckets.items()):
        output[band] = {}
        for name, rows in parts.items():
            risk = fsum(r for r, _ in rows)
            output[band][name] = {
                "cells": len(rows), "weighted_risks": risk,
                "gep_per_weighted_risk_aud": fsum(p for _, p in rows) / risk if risk else None,
            }
    return output


def _bridge(row, history, reference, pooled, selected):
    """Break the actual less forecast dollar gap into additive terms at test exposure."""
    components = dict.fromkeys(COMPONENTS, 0.0)
    prior = history.get(row.group, [])
    risk = row.risk
    prediction = risk * selected.get(row.group, pooled)
    gap = row.incurred - prediction
    past_risk = fsum(c.risk for c in prior)
    raw = prior_paid = None
    if row.group in selected:
        support = "common_supported"
        raw = fsum(c.incurred for c in prior) / past_risk
        components["common_support_shift_aud"] = risk * (reference - pooled)
        components["common_mix_shift_aud"] = risk * (raw - reference)
        within = row.incurred - risk * raw
        if row.paid is not None and all(c.paid is not None for c in prior):
            prior_paid = fsum(c.paid for c in prior) / past_risk
            paid_delta = row.paid - risk * prior_paid
            components["within_paid_aud"] = paid_delta
            components["within_case_movement_aud"] = within - paid_delta
        else:
            components["within_unsplit_aud"] = within
    else:
        support = "weak_history" if prior else "no_history"
        components[support + "_gap_aud"] = row.incurred - risk * pooled
    components["pooled_less_credibility_aud"] = risk * pooled - prediction
    _reconcile(fsum(components.values()), gap)
    status = "unusable" if row.reports is None else ("positive" if row.reports else "zero_visible")
    return {
        "underwriting_year": row.year, "product": row.product, "indemnity_limit_band": row.limit_band,
        "occupation_group": row.occupation, "support": support, "new_report_count_status": status,
        "weighted_risks": risk, "fit_weighted_risks": past_risk,
        "common_reference_per_risk_aud": reference if raw is not None else None,
        "pooled_per_risk_aud": pooled, "raw_fit_per_risk_aud": raw,
        "fit_paid_per_risk_aud": prior_paid, "current_paid_aud": row.paid,
        "payment_split_available": prior_paid is not None,
        "actual_aud": row.incurred, "forecast_aud": prediction,
        **components, "actual_less_forecast_aud": gap,
    }


def _summarise(rows, score):
    def subtotal(subset):
        return {"cells": len(subset), **{
            field: fsum(r[field] for r in subset)
            for field in ("weighted_risks", "actual_aud", "forecast_aud", "actual_less_forecast_aud")
        }}

    totals = subtotal(rows)
    components = {k: fsum(r[k] for r in rows) for k in COMPONENTS}
    if totals["cells"] != score["cells"]:
        raise ValueError("Liability bridge cell count does not match benchmark")
    _reconcile(totals["weighted_risks"], score["weighted_risks"])
    _reconcile(totals["actual_aud"], score["incurred_aud"])
    _reconcile(totals["forecast_aud"], score["credibility_prediction_aud"])
    _reconcile(fsum(components.values()), totals["actual_less_forecast_aud"])
    return {
        **totals, "components": components,
        "within_unsplit_cells": sum(r["support"] == "common_supported" and
                                    not r["payment_split_available"] for r in rows),
        "by_new_report_count_status": {
            s: subtotal([r for r in rows if r["new_report_count_status"] == s])
            for s in ("positive", "zero_visible", "unusable")
        },
        "by_support": {
            s: subtotal([r for r in rows if r["support"] == s])
            for s in ("common_supported", "weak_history", "no_history")
        },
    }


def diagnose(cohorts, eligible, base, selected, years, scores):
    """Require the original cohort split and model outputs; never pass these diagnostics back into fit."""
    if set(base) != {"PUB"} or set(years["fit"]) & set(years["test"]):
        raise ValueError("Bridge requires PUB alone and disjoint fit/test cohorts")
    history = defaultdict(list)
    matched = set()
    for c in cohorts:
        key = (c.year, *c.group)
        if key in matched or eligible.get(key) != (c.risk, c.premium):
            raise ValueError("Duplicate cell or inconsistent policy exposure")
        matched.add(key)
        if c.year in years["fit"]:
            history[c.group].append(c)
    bridge, summaries = [], {}
    for year in years["test"]:
        current = [r for r in cohorts if r.year == year]
        common = {r.group for r in current if r.group in selected}
        prior = [c for g in common for c in history[g]]
        if any(not history[g] for g in common):
            raise ValueError("Supported segment absent from fitting data")
        reference = fsum(c.incurred for c in prior) / fsum(c.risk for c in prior) if prior else None
        rows = [_bridge(c, history, reference, base["PUB"], selected) for c in current]
        summaries[str(year)] = _summarise(rows, scores[f"PUB_{year}"])
        bridge.extend(rows)
    summaries["paired_all"] = _summarise(bridge, scores["paired_all"])
    return {
        "basis": "Actual minus credibility prediction, nominal AUD. Positive = underprediction.",
        "use": "Retrospective matched data only; not a correction, inflation estimate or validation sample.",
        "eligible_policy_by_year_and_limit": {
            year: _selection(eligible, matched, year) for year in (*years["fit"], *years["test"])
        },
        "shortfall": summaries,
    }, bridge
