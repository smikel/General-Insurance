"""Validated, separately applied, local actuarial sensitivities."""
from datetime import date
import math

FIELDS = (
    "parameter", "scope", "value", "unit", "complement", "complement_unit",
    "effective_from", "effective_to", "available_as_of", "rationale", "evidence",
    "review_role", "decision",
)
REVIEW_ROLES = {"pricing_actuary", "reviewing_actuary", "portfolio_actuary"}


def iso(s, label):
    try:
        d = date.fromisoformat(s)
        if d.isoformat() != s:
            raise ValueError()
        return d
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be YYYY-MM-DD") from None


def finite(n, label):
    try:
        x = float(n)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a finite number") from None
    if not math.isfinite(x):
        raise ValueError(f"{label} must be a finite number")
    return x


def validate(rows, regions, valuation, cutoff):
    valuation, cutoff = iso(valuation, "valuation"), iso(cutoff, "cutoff")
    if cutoff > valuation:
        raise ValueError("Evidence cutoff cannot follow scenario valuation")
    accepted, audit = {}, []
    for i, row in enumerate(rows, start=2):
        if set(row) != set(FIELDS) or None in row.values():
            raise ValueError(f"Scenario row {i} has missing or excess fields")
        row = {k: v.strip() for k, v in row.items()}
        if not any(row.values()):
            continue
        key = (row["parameter"], row["scope"])
        if key[0] not in {"trend", "credibility"} or key[1] not in (set(regions) | {"ALL"}):
            raise ValueError(f"Scenario row {i} has an unsupported parameter or scope")
        if row["decision"] not in {"approved", "proposed", "rejected"}:
            raise ValueError(f"Scenario row {i} requires an explicit decision")
        if row["review_role"] not in REVIEW_ROLES or not row["rationale"] or not row["evidence"]:
            raise ValueError(f"Scenario row {i} requires rationale, evidence and an allowed role, not a name")
        start, end, available = (iso(row[c], f"scenario row {i} {c}") for c in
                                 ("effective_from", "effective_to", "available_as_of"))
        if not start <= end or available > cutoff:
            raise ValueError(f"Scenario row {i} has an invalid effective window or post-cutoff evidence")
        if row["unit"] != "proportion":
            raise ValueError(f"Scenario row {i} value unit must be proportion")
        value = finite(row["value"], f"scenario row {i} value")
        if key[0] == "trend":
            if value <= -1 or row["complement"] or row["complement_unit"]:
                raise ValueError(f"Scenario row {i} trend must exceed -100% and has no complement")
            comp = None
        else:
            comp = finite(row["complement"], f"scenario row {i} complement")
            if not 0 <= value <= 1 or comp < 0 or row["complement_unit"] != "source_amount_per_exposure":
                raise ValueError(f"Scenario row {i} has invalid credibility weight, complement or unit")
        if row["decision"] == "approved":
            if not start <= valuation <= end:
                raise ValueError(f"Scenario row {i} approved adjustment not effective at valuation")
            if key in accepted or (
                key[1] == "ALL" and any(k[0] == key[0] for k in accepted)
            ) or (key[0], "ALL") in accepted:
                raise ValueError(f"Scenario row {i} approved scope overlaps another approved scope")
            accepted[key] = (value, comp)
        audit.append({"source_csv_line": i, **row, "applied": row["decision"] == "approved",
                      "interpretation": "judgement_sensitivity_only"})
    return accepted, audit


def bridge(rows, adjustments):
    result = []
    for row in rows:
        scope = row["scope"]
        exp, raw, actual = [finite(row[k], k) for k in ("exposure", "baseline_amount", "actual_amount")]
        n = int(row["policies"])
        if exp <= 0 or raw <= 0 or actual < 0 or n <= 0:
            raise ValueError("Invalid baseline aggregate")
        trend, _ = adjustments.get(("trend", scope), adjustments.get(("trend", "ALL"), (0.0, None)))
        z, complement = adjustments.get(("credibility", scope),
                                        adjustments.get(("credibility", "ALL"), (1.0, None)))
        trended = raw * (1 + trend)
        cred = z * trended + (1 - z) * (complement or 0) * exp
        if not math.isfinite(cred) or cred < 0:
            raise ValueError("Invalid selected amount from the judgement")
        result.append(dict(scope=scope, policies=n, exposure=exp, actual_amount=actual, baseline_amount=raw,
                           baseline_rate=raw / exp, trend_proportion=trend, trend_impact=trended - raw,
                           trended_amount=trended, credibility_weight=z, complement_rate=complement,
                           credibility_impact=cred - trended, selected_amount=cred, selected_rate=cred / exp,
                           bridge_residual=(cred - raw) - ((trended - raw) + (cred - trended))))
    if not result:
        raise ValueError("No baseline rows")
    totals = {k: math.fsum(row[k] for row in result) for k in
              ("exposure", "actual_amount", "baseline_amount", "trend_impact", "trended_amount",
               "credibility_impact", "selected_amount", "bridge_residual")}
    totals.update(scope="ALL", policies=sum(r["policies"] for r in result),
                  baseline_rate=totals["baseline_amount"] / totals["exposure"],
                  selected_rate=totals["selected_amount"] / totals["exposure"])
    return result + [totals]
