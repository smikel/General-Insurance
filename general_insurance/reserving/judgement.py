"""Local reviewer overlay; never changes the fitted indications or score sheet."""
import csv
import io
from datetime import date

from .core import AS_OF, MODELS, numeric

JUDGEMENT = (
    "parameter", "entity", "origin", "model", "value", "unit", "effective_date",
    "available_as_of", "expires", "rationale", "evidence", "reviewer_role", "status",
)
APPROVED_ROLE = {"actuary", "reviewer", "approver", "appointed_actuary"}
PARAMETERS = {"elr", "tail"}
NOT_BASIS = "beyond-age-10 scenario; no realized age-10 benchmark applied to overlays"


def date_checked(raw, key):
    try:
        parsed = date.fromisoformat(raw)
        if parsed.isoformat() != raw:
            raise ValueError()
        return parsed
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {key} date; expected YYYY-MM-DD") from exc


def applies(row, i):
    return (row["model"] == i.model and row["entity"] in {"*", i.entity}
            and row["origin"] in {"*", str(i.year)})


def overlays(raw, indications, as_of=AS_OF):
    if raw is None:
        return [], {}
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    if tuple(reader.fieldnames or ()) != JUDGEMENT:
        raise ValueError("Judgement CSV must use the supplied template columns")
    checks, active = [], {}
    cutoff = date_checked(as_of, "run as-of")
    for line, row in enumerate(reader, start=2):
        try:
            if None in row or any(v is None for v in row.values()):
                raise ValueError("Wrong number of columns")
            row = {key: val.strip() for key, val in row.items()}
            param = row["parameter"]
            if param not in PARAMETERS or row["model"] not in MODELS:
                raise ValueError("Unsupported parameter or model")
            if row["entity"] != "*" and not (row["entity"].isascii() and row["entity"].isdecimal()):
                raise ValueError("Entity must be * or GRCODE")
            if row["origin"] not in {"*", *(str(y) for y in range(1998, 2008))}:
                raise ValueError("Origin must be * or a benchmark origin year")
            if param == "elr" and not row["model"].endswith("_bf"):
                raise ValueError("ELR applies only to a BF model")
            required_unit = "ratio" if param == "elr" else "factor"
            if row["unit"] != required_unit:
                raise ValueError(f"{param} must use {required_unit}")
            v = numeric(row["value"], param)
            if not (0 <= v <= 10 if param == "elr" else 1 <= v <= 10):
                raise ValueError("Out-of-range ELR or tail; check whether percent/ratio was intended")
            effective = date_checked(row["effective_date"], "effective")
            available = date_checked(row["available_as_of"], "available-as-of")
            expiry = date_checked(row["expires"], "expiry") if row["expires"] else None
            if effective != cutoff or available > cutoff:
                raise ValueError("Wrong effective valuation or not available at cutoff")
            if expiry and expiry < cutoff:
                raise ValueError("Expired judgement")
            if row["status"] not in {"proposed", "accepted"} or row["reviewer_role"] not in APPROVED_ROLE:
                raise ValueError("Unknown status or reviewer role")
            if not row["rationale"] or "\n" in row["rationale"] or "\n" in row["evidence"]:
                raise ValueError("Provide a one-line rationale and optional reference")
            matched = [i for i in indications if applies(row, i)]
            if not matched:
                raise ValueError("Scope has no eligible indications")
            for i in matched if row["status"] == "accepted" else ():
                key = (i.entity, i.year, i.model)
                targeted = active.setdefault(key, {})
                if param in targeted:
                    raise ValueError("Overlapping accepted judgement scopes; no silent precedence")
                targeted[param] = (v, line)
            checks.append({"csv_line": line, **row, "matching_indications": len(matched),
                           "applied": row["status"] == "accepted", "interpretation": "judgement only"})
        except ValueError as exc:
            raise ValueError(f"Judgement CSV row {line}: {exc}") from exc
    return checks, active


def selection(indications, active):
    results = []
    for i in indications:
        changed = active.get((i.entity, i.year, i.model), {})
        elr, elr_row = changed.get("elr", (i.elr, ""))
        tail, tail_row = changed.get("tail", (1.0, ""))
        before = i.projected() - i.paid
        revised_elr = i.projected(elr=elr) - i.paid
        after = i.projected(elr=elr, tail=tail) - i.paid
        results.append({"entity": i.entity, "origin": i.year, "model": i.model,
                        "lag_at_cutoff": i.age, "current_paid": i.paid, "current_observation": i.latest,
                        "starting_elr": i.elr, "selected_elr": elr, "selected_tail": tail,
                        "elr_source_row": elr_row, "tail_source_row": tail_row,
                        "age10_baseline_unpaid": before, "elr_impact": revised_elr - before,
                        "tail_impact_including_interaction": after - revised_elr,
                        "total_impact": after - before, "selected_unpaid": after,
                        "selected_horizon": "explicit beyond-age-10 tail scenario" if tail != 1 else "age 10",
                        "review_status": "accepted input; not a production approval" if changed else "unadjusted"})
    return results
