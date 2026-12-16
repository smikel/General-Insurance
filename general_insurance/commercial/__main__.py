"""One-occurrence-layer actuarial illustration. Standard library only."""
import argparse
import csv
import hashlib
import io
import json
import math
import sys
from copy import deepcopy
from datetime import date
from pathlib import Path

VERSION = "0.1.0"
BASIS = "occurrence-ground-up-indemnity-only"
PARAMETERS = {"frequency", "severity_trend", "credibility_weight"}
ROLES = {"pricing_actuary", "chief_actuary", "pricing_committee"}
JUDGEMENT_FIELDS = (
    "parameter", "scope", "value", "unit", "effective_date", "available_as_of",
    "expiry", "rationale", "evidence", "approver_role", "status",
)
DRIVERS = (
    ("underlying limit mix", "Changes attaching exposure", "judgement-only: contract mechanism",
     "not assessed: prospective exposure transport assumption", "No extrapolation to unmatched attaching limits"),
    ("severity trend", "Lifts ground-up claims towards attachment", "judgement-only: selected factor",
     "not assessed: no authorised matched holdout", "Scenario only; no causal or predictive reliance"),
    ("case development and reporting", "Reported claims and costs may be immature",
     "judgement-only: supplied factors", "not assessed: no historical valuation vintages",
     "Do not also apply an aggregate LDF that already includes unreported occurrences"),
)

EXAMPLE = {
    "source": "repository-authored synthetic arithmetic fixture",
    "scope": "illustrative-liability", "currency": "AUD", "basis": BASIS,
    "as_of": "2025-12-31", "coverage_start": "2026-01-01", "coverage_end": "2026-12-31",
    "attachment": 1_000_000, "width": 1_000_000, "fixed_expenses": 100_000,
    "premium_expense_fraction": 0.2, "profit_fraction": 0,
    "frequency": 0.04, "severity_trend": 1, "case_factor": 1.25, "report_fraction": 1,
    "history_start": "2025-01-01", "history_end": "2025-12-31",
    "valuation_date": "2025-12-31",
    "complete_case_census": True,
    "terms": {"primary_deductible": 0, "annual_aggregate": None, "share": 1},
    "severity": [
        {"loss": 500_000, "weight": .8}, {"loss": 1_500_000, "weight": .15},
        {"loss": 2_500_000, "weight": .05},
    ],
    "exposures": [
        {"primary_limit": 1_000_000, "prospective": 750, "historical": 500},
        {"primary_limit": 2_000_000, "prospective": 250, "historical": 500},
    ],
    "cases": [
        {"occurrence_key": "fixture-a", "primary_limit": 2_000_000, "case_incurred": 1_600_000,
         "occurrence_date": "2025-03-20", "report_date": "2025-04-01", "available_as_of": "2025-12-31"},
        {"occurrence_key": "fixture-b", "primary_limit": 2_000_000, "case_incurred": 1_600_000,
         "occurrence_date": "2025-06-01", "report_date": "2025-06-02", "available_as_of": "2025-12-31"},
    ],
}


def require(condition, error):
    if not condition:
        raise ValueError(error)


def check_keys(row, fields, table):
    require(isinstance(row, dict) and row.keys() == set(fields), f"{table}: missing or unknown fields")


def num(value, field, *, strictly_positive=False, maximum=None):
    require(type(value) in (int, float) and math.isfinite(value), f"{field}: expected finite number")
    require(value > 0 if strictly_positive else value >= 0, f"{field}: outside the permitted range")
    require(maximum is None or value <= maximum, f"{field}: outside the permitted range")
    return value


def asdate(value, field):
    require(isinstance(value, str), f"{field}: expected YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field}: expected YYYY-MM-DD") from None
    require(parsed.isoformat() == value, f"{field}: expected YYYY-MM-DD")
    return parsed


def validate(data):
    check_keys(data, EXAMPLE, "input")
    for key in ("source", "scope"):
        require(isinstance(data[key], str) and data[key].strip(), f"{key}: expected nonempty text")
    currency = data["currency"]
    require(isinstance(currency, str) and len(currency) == 3 and currency.isascii()
            and currency.isalpha() and currency.isupper(), "currency: expected one uppercase ISO-style code")
    require(data["basis"] == BASIS, "unsupported coverage or claims basis")
    check_keys(data["terms"], EXAMPLE["terms"], "terms")
    terms = data["terms"]
    require(num(terms["primary_deductible"], "deductible") == 0
            and terms["annual_aggregate"] is None and num(terms["share"], "share") == 1,
            "deductibles, aggregates and shares other than 100% are unsupported")
    for field in ("width", "severity_trend", "case_factor", "report_fraction"):
        num(data[field], field, strictly_positive=True, maximum=1 if field == "report_fraction" else None)
    for field in ("attachment", "frequency", "fixed_expenses", "premium_expense_fraction", "profit_fraction"):
        num(data[field], field)
    require(data["premium_expense_fraction"] + data["profit_fraction"] < 1,
            "expenses plus profit fraction must be below one")
    cut, val, first, last, start, end = (
        asdate(data[name], name) for name in
        ("as_of", "valuation_date", "history_start", "history_end", "coverage_start", "coverage_end")
    )
    require(first <= last <= val <= cut < start <= end, "incompatible historical, valuation, cutoff or target dates")
    require(data["complete_case_census"] is True, "historical data require the complete reported case census")
    for table in ("severity", "exposures", "cases"):
        require(isinstance(data[table], list), f"{table}: expected rows")
    for row in data["severity"]:
        check_keys(row, ("loss", "weight"), "severity")
        num(row["loss"], "severity.loss")
        num(row["weight"], "severity.weight", strictly_positive=True, maximum=1)
    require(math.isclose(math.fsum(row["weight"] for row in data["severity"]), 1, abs_tol=1e-12,
                         rel_tol=0), "severity weights must sum to one")
    exposures = {}
    for row in data["exposures"]:
        check_keys(row, ("primary_limit", "prospective", "historical"), "exposure")
        limit = num(row["primary_limit"], "primary limit", strictly_positive=True)
        require(limit not in exposures, "duplicate exposure stratum")
        exposures[limit] = num(row["historical"], "historical risk-years")
        num(row["prospective"], "prospective risk-years")
    require(math.fsum(row["prospective"] for row in data["exposures"]) > 0, "no prospective risk-years")
    seen = set()
    for row in data["cases"]:
        check_keys(row, EXAMPLE["cases"][0], "case")
        key = row["occurrence_key"]
        require(isinstance(key, str) and key.strip() and key not in seen, "invalid or duplicate occurrence key")
        seen.add(key)
        limit = num(row["primary_limit"], "case primary limit", strictly_positive=True)
        require(exposures.get(limit, 0) > 0, "case has no corresponding historical exposure")
        num(row["case_incurred"], "case ground-up incurred")
        event, reporting, known = (asdate(row[field], field) for field in
                                   ("occurrence_date", "report_date", "available_as_of"))
        require(first <= event <= last and event <= reporting <= val <= known <= cut,
                "case dates are outside cohort, valuation or information cutoff")


def layer(ground_up, primary_limit, attachment, width):
    return min(max(min(ground_up, primary_limit) - attachment, 0), width)


def calculate(data):
    """Return unrounded loss costs; do not round intermediate layer allocations."""
    attachment, width = data["attachment"], data["width"]
    projected = {}
    for row in data["cases"]:
        limit = row["primary_limit"]
        raw = row["case_incurred"]
        factor = data["case_factor"]
        trend = data["severity_trend"]
        payouts = projected.setdefault(limit, [0, 0.0, 0.0, 0.0, 0.0])
        developed = raw * factor
        trended = developed * trend
        require(math.isfinite(trended), "developed or trended case magnitude exceeded")
        payouts[0] += 1
        payouts[1] += raw
        payouts[2] += layer(raw, limit, attachment, width)
        payouts[3] += layer(developed, limit, attachment, width)
        payouts[4] += layer(trended, limit, attachment, width)

    totals = []
    for row in sorted(data["exposures"], key=lambda item: item["primary_limit"]):
        limit, exp, hist = (row["primary_limit"], row["prospective"], row["historical"])
        count, gross, raw_layer, developed_layer, trend_layer = projected.get(limit, [0, 0., 0., 0., 0.])
        available = not exp or limit <= attachment or hist > 0
        expected_severity = math.fsum(
            item["weight"] * layer(item["loss"], limit, attachment, width)
            for item in data["severity"]
        )
        exp_loss = exp * data["frequency"] * expected_severity
        # Reporting completeness adjusts the occurrence count. It is not a case-severity LDF.
        exp_hist = (trend_layer / data["report_fraction"] / hist * exp if exp and limit > attachment
                    and hist else 0.0 if available else None)
        support = ("outside prospective mix" if not exp else "contract excludes layer" if limit <= attachment
                   else "no historical attaching exposure" if not available else
                   "zero reported occurrences" if not count else "observed")
        totals.append(dict(primary_limit=limit, prospective_risk_years=exp, historical_risk_years=hist,
                           observed_occurrences=count, reported_ground_up_incurred=gross, raw_layer=raw_layer,
                           developed_layer=developed_layer, trended_layer=trend_layer,
                           reported_to_ultimate_occurrence_adjusted_layer=trend_layer / data["report_fraction"],
                           exposure_loss=exp_loss, experience_loss=exp_hist, experience_support=support))
    exposure = math.fsum(row["exposure_loss"] for row in totals)
    experience = None if any(row["experience_loss"] is None for row in totals) else math.fsum(
        row["experience_loss"] for row in totals
    )
    return exposure, experience, totals


def premium(loss, data):
    if loss is None:
        return None
    return (loss + data["fixed_expenses"]) / (1 - data["premium_expense_fraction"] - data["profit_fraction"])


def validate_judgements(records, data):
    cut, start = asdate(data["as_of"], "as_of"), asdate(data["coverage_start"], "coverage_start")
    units = {"frequency": "occurrences_per_risk_year", "severity_trend": "factor",
             "credibility_weight": "fraction"}
    seen, accepted, review = set(), {}, []
    for record in records:
        check_keys(record, JUDGEMENT_FIELDS, "judgement")
        require(all(isinstance(value, str) for value in record.values()),
                "judgement values must be CSV text")
        key = record["parameter"]
        require(key in PARAMETERS and record["scope"] == data["scope"], "unsupported judgement target or scope")
        require(key not in seen, "duplicate judgement target/scope")
        seen.add(key)
        require(record["unit"] == units[key], "incompatible judgement unit")
        effective = asdate(record["effective_date"], "effective date")
        available = asdate(record["available_as_of"], "judgement available date")
        require(effective <= start and available <= cut, "future-effective or unavailable judgement")
        if record["expiry"]:
            require(asdate(record["expiry"], "expiry") >= start, "expired judgement")
        require(record["status"] in {"draft", "approved"}, "unknown judgement status")
        require(record["rationale"].strip() and record["evidence"].strip(), "rationale and evidence required")
        require(record["approver_role"] in ROLES if record["status"] == "approved"
                else record["approver_role"] in ROLES or not record["approver_role"],
                "invalid approval role")
        try:
            value = float(record["value"])
        except ValueError:
            raise ValueError("judgement value must be numeric") from None
        num(value, "judgement value", strictly_positive=key == "severity_trend",
            maximum=1 if key == "credibility_weight" else None)
        review.append(dict(record, applied="yes" if record["status"] == "approved" else "no"))
        if record["status"] == "approved":
            accepted[key] = value
    return accepted, review


def run(data, judgements=()):
    validate(data)
    approved, review = validate_judgements(judgements, data)
    raw_e, raw_x, raw_strata = calculate(data)
    raw = {"exposure_loss": raw_e, "experience_loss": raw_x,
           "exposure_premium": premium(raw_e, data), "experience_premium": premium(raw_x, data)}
    chosen = deepcopy(data)
    e, x, strata = raw_e, raw_x, raw_strata
    weight, blend, bridge = None, None, []
    # Fixed order for reproducible dollar attribution. Frequency affects exposure only, severity trend experience only.
    for key in ("frequency", "severity_trend", "credibility_weight"):
        if key not in approved:
            continue
        previous_e, previous_x = e, x
        previous_setting = chosen.get(key)
        if key == "credibility_weight":
            weight = approved[key]
            require(x is not None or weight == 0, "positive credibility requires a supported experience indication")
            blend = e if weight == 0 else x * weight + e * (1 - weight)
        else:
            chosen[key] = approved[key]
            e, x, strata = calculate(chosen)
        bridge.append(dict(parameter=key, scope=data["scope"], before_value=previous_setting,
                           after_value=approved[key], before_exposure_loss=previous_e,
                           after_exposure_loss=e, delta_exposure_loss=e-previous_e,
                           before_experience_loss=previous_x, after_experience_loss=x,
                           delta_experience_loss=None if x is None else x-previous_x,
                           delta_exposure_premium=premium(e, data)-premium(previous_e, data),
                           delta_experience_premium=None if x is None else premium(x, data)-premium(previous_x, data),
                           selected_blend_loss=blend, blend_delta_vs_selected_exposure_loss=None if blend is None else blend-e,
                           selected_blend_premium=premium(blend, data),
                           blend_delta_vs_selected_exposure_premium=None if blend is None else premium(blend, data)-premium(e, data)))
    selected = {"exposure_loss": e, "experience_loss": x, "exposure_premium": premium(e, data),
                "experience_premium": premium(x, data), "blend_loss": blend,
                "blend_premium": premium(blend, data), "credibility_weight": weight,
                "status": "recorded approved judgement applied" if approved else
                "unapproved draft; no selection applied" if review else "no judgement supplied"}
    checks = {"reported_occurrences": len(data["cases"]),
              "prospective_risk_years": math.fsum(row["prospective"] for row in data["exposures"]),
              "historical_risk_years": math.fsum(row["historical"] for row in data["exposures"]),
              "raw_reported_ground_up_total": math.fsum(row["case_incurred"] for row in data["cases"]),
              "unmatched_attaching_strata": sum(row["experience_loss"] is None for row in strata),
              "zero_reported_attaching_strata": sum(row["experience_support"] == "zero reported occurrences" for row in strata),
              "eligible_scope": "fixed one-occurrence-layer arithmetic only; no predictive validation"}
    return dict(raw=raw, selected=selected, checks=checks, bridge=bridge,
                raw_strata=raw_strata, selected_strata=strata, judgement_review=review)


def csv_text(rows, fields):
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fields)
    writer.writeheader()
    for row in rows:
        # Keep locally supplied narrative/evidence inert if opened in Excel.
        writer.writerow({key: "'" + value if isinstance(value, str)
                         and (value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))) else value
                         for key, value in row.items()})
    return out.getvalue()


def encoded(value):
    return json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"


def read_csv(raw):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    require(tuple(reader.fieldnames or ()) == JUDGEMENT_FIELDS, "invalid judgement CSV header")
    return list(reader)


def build_pack(result, data, source, judgement_source=None):
    # Keep member/case identifiers and private source rows out of all artifacts.
    fields = ("driver", "mechanism", "evidence", "held_out_or_ablation", "reliance")
    summary = {key: result[key] for key in ("raw", "selected", "checks")}
    assumptions = {key: value for key, value in data.items() if key not in {"cases", "exposures"}}
    bridge_fields = (
        "parameter", "scope", "before_value", "after_value", "before_exposure_loss",
        "after_exposure_loss", "delta_exposure_loss", "before_experience_loss",
        "after_experience_loss", "delta_experience_loss", "delta_exposure_premium",
        "delta_experience_premium", "selected_blend_loss", "blend_delta_vs_selected_exposure_loss",
        "selected_blend_premium", "blend_delta_vs_selected_exposure_premium",
    )
    out = {
        "summary.json": encoded(summary),
        "assumptions.json": encoded(assumptions),
        "indications.csv": csv_text(
            [{"stage": stage, "metric": key, "value": value}
             for stage in ("raw", "selected") for key, value in result[stage].items()],
            ("stage", "metric", "value")),
        "raw_strata.csv": csv_text(result["raw_strata"], tuple(result["raw_strata"][0])),
        "selected_strata.csv": csv_text(result["selected_strata"], tuple(result["selected_strata"][0])),
        "judgement_review.csv": csv_text(result["judgement_review"], (*JUDGEMENT_FIELDS, "applied")),
        "judgement_template.csv": csv_text([], JUDGEMENT_FIELDS),
        "judgement_bridge.csv": csv_text(result["bridge"], bridge_fields),
        "driver_evidence.csv": csv_text([dict(zip(fields, row)) for row in DRIVERS], fields),
        "README.txt": (
            "One occurrence layer, " + data["currency"] + ", indemnity only.\n"
            "Raw and selected indications are distinct. Blank experience is not zero.\n"
            "Unmatched prospective attaching limits suppress experience; see strata for details.\n"
            "Recorded approval status is supplied locally; this tool does not authenticate approvers.\n"
            "No held-out claims validation, production approval, or predictive ranking is claimed.\n"
        ),
    }
    manifest = {
        "version": VERSION, "scope": data["scope"], "as_of": data["as_of"], "basis": BASIS,
        "schema_version": 1, "valuation_date": data["valuation_date"], "currency": data["currency"],
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "judgement_sha256": None if judgement_source is None else hashlib.sha256(judgement_source).hexdigest(),
        "outputs_sha256": {name: hashlib.sha256(body.encode("utf-8-sig") if name.endswith(".csv") else
                                               body.encode()).hexdigest() for name, body in out.items()},
        "holdout_status": "not performed (arithmetic pilot)",
    }
    out["manifest.json"] = encoded(manifest)
    return out


def no_duplicate_json(pairs):
    out = {}
    for key, value in pairs:
        require(key not in out, "duplicate JSON key")
        out[key] = value
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--example", action="store_true", help="run the repository-authored synthetic example")
    src.add_argument("--write-example", type=Path, help="save example input JSON to a new file only")
    src.add_argument("--input", type=Path, help="read validated local JSON")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--out", type=Path, help="write an audit pack to a new directory")
    target.add_argument("--stdout", action="store_true", help="print summary, without writing files")
    parser.add_argument("--judgements", type=Path, help="optional local judgement CSV")
    args = parser.parse_args(argv)
    try:
        if args.write_example is not None:
            require(not (args.out or args.stdout or args.judgements), "write-example does not accept other options")
            with args.write_example.open("x", encoding="utf-8", newline="") as handle:
                handle.write(encoded(EXAMPLE))
            return 0
        require(args.stdout or args.out is not None, "use --out or --stdout")
        raw = encoded(EXAMPLE).encode() if args.example else args.input.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=no_duplicate_json)
        judgement_raw = None if args.judgements is None else args.judgements.read_bytes()
        rows = () if judgement_raw is None else read_csv(judgement_raw)
        result = run(data, rows)
        pack = build_pack(result, data, raw, judgement_raw)
        if args.stdout:
            print(pack["summary.json"], end="")
        else:
            args.out.mkdir(exist_ok=False)
            for name, body in pack.items():
                with (args.out / name).open("x", encoding="utf-8-sig" if name.endswith(".csv")
                                            else "utf-8", newline="") as handle:
                    handle.write(body)
            print("Audit pack written; see manifest.json and indications.csv.")
    except (OSError, OverflowError):
        print("commercial pricing: file operation failed or numeric magnitude exceeded", file=sys.stderr)
        return 2
    except (ValueError, UnicodeError) as exc:
        if isinstance(exc, (UnicodeError, json.JSONDecodeError)):
            exc = "invalid input encoding or JSON"
        print(f"commercial pricing: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
