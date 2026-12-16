"""Aggregate monitoring and a frozen, illustrative No Card frequency overlay."""
import math

import numpy as np

from .model import metric


RISK = ("age_band", "vehicle_use", "vehicle_category", "fuel_type")
DURATION = ("(0, 25%]", "(25%, 50%]", "(50%, 75%]", "(75%, 100%)", "100%")
STATUS = "Exploratory replay: year 9 was previously inspected. No independent year validates this rule."


def freeze(training_ae, development_ae, persistence):
    """Decide before scoring the final portfolio. No final data are inputs."""
    if not 0 <= persistence <= 1:
        raise ValueError("Persistence must be a fraction from 0 to 1")
    if not all(math.isfinite(x) and x > 0 for x in (training_ae, development_ae)):
        raise ValueError("Positive finite earlier actual/expected ratios required")
    drift = development_ae / training_ae
    return {"training_ae": training_ae, "development_ae": development_ae,
            "earlier_relative_drift": drift, "log_persistence": persistence,
            "factor_on_development_scaled": drift ** persistence}


def segment_totals(frame, duration):
    """Keep volume and event sums, not unweighted averages of individual rates."""
    if duration:
        idx = np.searchsorted([.25, .5, .75], frame.exposure)
        idx[frame.exposure.eq(1)] = 4
        by = [np.asarray(DURATION)[idx]]
    else:
        by = [frame[k] for k in RISK]
    grouped = frame.groupby(by, observed=True)[["exposure", "num_nc"]].sum()
    return {(str(k),) if duration else tuple(map(str, k)): (float(e), int(n))
            for k, e, n in grouped.itertuples(name=None)}


def bridge(left, right):
    """Exact symmetric frequency attribution; never invent a rate for absent exposure."""
    e0, e1 = (math.fsum(e for e, n in side.values()) for side in (left, right))
    c0, c1 = (sum(n for e, n in side.values()) for side in (left, right))
    rows = []
    for key in sorted(left.keys() | right.keys()):
        x, a = left.get(key, (0., 0))
        y, b = right.get(key, (0., 0))
        s0, s1 = x / e0, y / e1
        r0, r1 = a / x if x else None, b / y if y else None
        if x and y:
            mix = (s1 - s0) * (r0 + r1) / 2
            within = (r1 - r0) * (s0 + s1) / 2
            unmatched = 0.
        else:
            mix = within = 0.
            unmatched = b / e1 - a / e0
        rows.append({"cell": key, "prior_exposure": x, "current_exposure": y,
                     "prior_share": s0, "current_share": s1,
                     "prior_claims": a, "current_claims": b, "prior_rate": r0, "current_rate": r1,
                     "mix": mix, "within": within, "entry_exit": unmatched})
    parts = {k: math.fsum(r[k] for r in rows) for k in ("mix", "within", "entry_exit")}
    # First move exposure volume at the original rate, then rates at current volume.
    counts = {"volume": (e1 - e0) * c0 / e0, **{k: v * e1 for k, v in parts.items()}}
    if not math.isclose(math.fsum(counts.values()), c1 - c0, abs_tol=1e-7, rel_tol=1e-12):
        raise ValueError("Claim-count attribution did not reconcile")
    return {"frequency_change": c1 / e1 - c0 / e0, "frequency_parts": parts,
            "claims_change": c1 - c0, "claim_parts": counts, "cells": rows}


def compare(model, plan, final, prediction):
    """Hold final policies and exposure fixed for both alternatives."""
    w = final.exposure.to_numpy()
    actual = final.num_nc.to_numpy() / w
    rows = []
    for label, factor in (("lagged", 1.), ("overlay", plan["factor_on_development_scaled"])):
        row = metric("num_nc_per_exposure", model, actual, prediction * factor, w, 1)
        gap = row["expected_total"] - row["actual_total"]
        rows.append({**row, "basis": label, "expected_less_actual": gap,
                     "bias_over_actual": gap / row["actual_total"] if row["actual_total"] else None})
    return rows


def monitor(cohorts, selected, plans, predictions):
    metrics = [row for model, plan in plans.items()
               for row in compare(model, plan, cohorts[-1], predictions[model])]
    movements = {}
    for name, duration in (("risk", False), ("duration", True)):
        early, middle, late = (segment_totals(d, duration) for d in cohorts)
        movements[name] = {"dimensions": ["earned_fraction"] if duration else RISK,
                           "7_to_8": bridge(early, middle), "8_to_9": bridge(middle, late)}
    # Separate source series only: counts need not represent disjoint incidents.
    rates = [{"year": int(d.year.iloc[0]), **{k: float(d[k].sum() / d.exposure.sum())
              for k in ("num_nc", "num_cg", "num_cd", "num_fcg") if k in d}} for d in cohorts]
    return {"status": STATUS, "decision_years": [7, 8], "assessment_year": 9,
            "selected_before_assessment": selected, "frozen_plans": plans, "assessment": metrics,
            "attribution": movements, "source_rates_per_policy_year": rates,
            "interpretation": [
                "Shift-share parts add within a view only. Earned duration is diagnostic, not a rating input.",
                "Within-cell movement includes unmeasured mix, coding, and claim maturity, not just risk.",
                "Other count columns are context, never features or a combined event count.",
                "Positive bias means excess predicted claims. No overlay is adopted automatically.",
            ]}


def markdown(report):
    m = report["monitoring"]
    selected = m["selected_before_assessment"]
    p = m["frozen_plans"][selected]
    rows = [r for r in m["assessment"] if r["model"] == selected]
    lag, scenario = rows
    lines = [
        "# European motor | No Card frequency review",
        "", "**" + m["status"] + "**", "",
        f"Year 9: {lag['actual_total']:,.0f} observed claims on {lag['denominator']:,.1f} earned years. "
        f"The middle-year selection ({selected}) expected {lag['expected_total']:,.1f} after lagged calibration. "
        f"The illustrative overlay expected {scenario['expected_total']:,.1f}.",
        "", "## Prediction bias on the same year 9 book", "",
        "Positive bias means overprediction. A/E is actual divided by expected counts.", "",
        "| Model | Basis | Expected | Excess | Bias vs actual | A/E | Poisson deviance |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in m["assessment"]:
        bias = "n/a" if r["bias_over_actual"] is None else f"{r['bias_over_actual']:+.2%}"
        lines.append(f"| {r['model']} | {r['basis']} | {r['expected_total']:,.1f} | "
                     f"{r['expected_less_actual']:+,.1f} | {bias} | {r['actual_expected']:.4f} | "
                     f"{r['deviance']:.8f} |")
    lines += ["", "## Earlier-only decision", "",
              "Lagged = year 7 model scaled by year 8 A/E. Overlay = lagged × (raw year 8 A/E ÷ "
              "raw year 7 A/E) raised to the chosen persistence. No year 9 scale or reranking.", "",
              f"Selected model: ({p['development_ae']:.5f} ÷ {p['training_ae']:.5f}) "
              f"^ {p['log_persistence']:.3f} = **{p['factor_on_development_scaled']:.5f}×**. "
              "This is an assumption, not a fitted trend or production recommendation.",
              "", "## What changed in observed claims?", "",
              "Count effects: change volume at the previous frequency, then change the mix and "
              "within-cell rates at current exposure. Each row is a separate explanation; do not add views.",
              "", "| View | Years | Volume | Exposure mix | Within | Entry/exit | Total change |",
              "|---|---|---:|---:|---:|---:|---:|"]
    for view, obj in m["attribution"].items():
        for period in ("7_to_8", "8_to_9"):
            b = obj[period]
            parts = b["claim_parts"]
            lines.append(f"| {view} | {period.replace('_to_', ' → ')} | {parts['volume']:+,.2f} | "
                         f"{parts['mix']:+,.2f} | {parts['within']:+,.2f} | {parts['entry_exit']:+,.2f} | "
                         f"{b['claims_change']:+,} |")
    lines += ["", "Risk cells: age band × vehicle use × vehicle category × fuel. "
              "Duration: fraction of the policy year earned. Small cells are retained for reconciliation only.",
              "The five largest risk cells below are fixed by year 8 exposure, not year 9 outcomes."]
    for view, heading, dimension in (("risk", "Largest risk cells", "Age / use / category / fuel"),
                                     ("duration", "Earned duration", "Fraction of year")):
        cells = m["attribution"][view]["8_to_9"]["cells"]
        if view == "risk":
            cells = sorted(cells, key=lambda r: -r["prior_share"])[:5]
        else:
            cells = sorted(cells, key=lambda r: DURATION.index(r["cell"][0]))
        lines += ["", f"## {heading}", "",
                  f"| {dimension} | Year 8 share | Year 9 share | NC per 100 in 8 | NC per 100 in 9 | Within claims |",
                  "|---|---:|---:|---:|---:|---:|"]
        for r in cells:
            old, new = ("n/a" if r[k] is None else f"{100*r[k]:.3f}" for k in ("prior_rate", "current_rate"))
            within = r["within"] * lag["denominator"]
            lines.append(f"| {' / '.join(r['cell'])} | {r['prior_share']:.2%} | {r['current_share']:.2%} | "
                         f"{old} | {new} | {within:+,.1f} |")
    rates = m["source_rates_per_policy_year"]
    lines += ["", "## Other source counts as context", "",
              "Separate rates per 100 earned years. Do not add these series.", "",
              "| Column | 7 | 8 | 9 |", "|---|---:|---:|---:|"]
    for k in rates[0]:
        if k != "year":
            lines.append(f"| {k} | " + " | ".join(f"{r[k]*100:.3f}" for r in rates) + " |")
    lines += ["", "## Limits", "", *["- " + note for note in m["interpretation"]],
              "- Verify coding, claim development and an untouched later year before changing a rate.",
              "", f"Source: [CASdatasets euMTPL]({report['source']['official_download']})."]
    return "\n".join(lines) + "\n"
