"""Local, filing-specific P&C underwriting bridge. No model fitting or network access."""

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

SOURCE = "https://www.sec.gov/Archives/edgar/data/1042046/000104204626000010/afg-20251231.htm"
FILED = date(2026, 2, 25)
END = date(2026, 12, 31)
PIN = "dd510532d475bc91d3a4c98abdf9ac6b0def902a7e509e6823e2bfb8c3938fdd"
# Note C, F-15. Each first context covers 2025; +1 is 2024, +2 is 2023.
CONTEXTS = {"property_transport": 66, "casualty": 69, "financial": 72, "other_lines": 81, "pc_total": 75}
YEARS = (2023, 2024, 2025)
MEASURES = {
    "premium": "us-gaap:PremiumsEarnedNet",
    "claims_lae": "us-gaap:PolicyholderBenefitsAndClaimsIncurredNet",
    "expenses": "us-gaap:SellingGeneralAndAdministrativeExpense",
    "result": "afg:PropertyAndCasualtyInsuranceUnderwritingIncomeLoss",
}
HEADER = ("line", "driver", "growth_pct", "year_end", "available_on", "expires_on",
          "status", "reviewer_role", "rationale", "evidence")
ZERO = Decimal(0)


@dataclass(frozen=True)
class Account:
    premium: Decimal | None
    claims_lae: Decimal
    expenses: Decimal | None

    @property
    def result(self):
        # Other lines has a disclosed loss only, not a disclosed earned premium or expense.
        if self.premium is None and self.expenses is None:
            return -self.claims_lae
        return self.premium - self.claims_lae - self.expenses

    @property
    def margin_pct(self):
        return (100 * self.result / self.premium).quantize(Decimal("0.0001")) if self.premium else None


def aggregate(lines):
    # Other lines contributes only its reported loss. Never sum ratios or add the total twice.
    business = [lines[k] for k in ("property_transport", "casualty", "financial")]
    return Account(sum(x.premium for x in business),
                   sum(x.claims_lae for x in business) + lines["other_lines"].claims_lae,
                   sum(x.expenses for x in business))


def read_filing(raw):
    # SEC may append a rotating empty external script. Never run it, or parse unpinned XML.
    clean = re.sub(rb'<script[^<>]* src="[^"<>]+"></script>(?=</body></html>\s*\Z)', b"", raw)
    if hashlib.sha256(clean).hexdigest() != PIN:
        raise ValueError("Expected original SEC AFG 2025 10-K bytes (not a viewer page or another vintage)")
    root = ET.fromstring(clean)
    # Pin allows these source-specific table ordinals and contexts, not a generic XBRL parser.
    tables = root.findall(".//{*}table")
    contexts = {c.get("id"): c for c in root.findall(".//{*}context")}
    history, audit = {}, []
    for year in YEARS:
        lines = {}
        for line, base in CONTEXTS.items():
            ref = f"c-{base + 2025 - year}"
            ctx = contexts[ref]
            if (ctx.findtext(".//{*}identifier") != "0001042046" or
                    ctx.findtext(".//{*}startDate") != f"{year}-01-01" or
                    ctx.findtext(".//{*}endDate") != f"{year}-12-31"):
                raise ValueError("Unexpected entity or period")
            values, ids = {}, []
            for table, page in ((tables[88], "F-15"), (tables[87], "F-14")):
                for key, name in MEASURES.items():
                    if page == "F-14" and key != "result":
                        continue  # separate underwriting control in segment earnings
                    if line == "other_lines" and key in ("premium", "expenses"):
                        continue
                    facts = [x for x in table.findall(".//{*}nonFraction")
                             if x.get("contextRef") == ref and x.get("name") == name]
                    if len(facts) != 1 or facts[0].get("unitRef") != "usd" or facts[0].get("scale") != "6":
                        raise ValueError(f"Missing, duplicated or mis-scaled {key} for {ref}")
                    fact = facts[0]
                    amount = Decimal(fact.get("sign", "") + "".join(fact.itertext()).strip().replace(",", ""))
                    values[key if page == "F-15" else "control"] = amount
                    ids.append(fact.get("id"))
            a = Account(values.get("premium"), values["claims_lae"], values.get("expenses"))
            if a.result != values["result"] or a.result != values["control"]:
                raise ValueError(f"Unreconciled earnings control for {ref}")
            lines[line] = a
            audit.append((year, line, a.premium, a.claims_lae, a.expenses, a.result, a.margin_pct,
                          values["result"], values["control"], a.result - values["result"], ref, ";".join(ids)))
        if aggregate(lines) != lines["pc_total"]:
            raise ValueError(f"Unreconciled P&C line roll-up for {year}")
        history[year] = lines
    return history, audit


def selections(raw, as_of):
    if not FILED <= as_of <= END:
        raise ValueError("As-of date must be from the filing date through the scenario year-end")
    if raw is None:
        return {}, []
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    if tuple(next(reader, ())) != HEADER:
        raise ValueError("Use the exact assumptions-template.csv header")
    rates, rows = {}, []
    for row in reader:
        if len(row) != len(HEADER) or not all(x.strip() for x in row):
            raise ValueError("Complete all judgement fields")
        line, key, pct, year_end, available, expiry, status, *_ = row
        if (line not in CONTEXTS or line == "pc_total" or key not in ("premium", "claims_lae", "expenses")
                or (line == "other_lines" and key != "claims_lae") or (line, key) in rates):
            raise ValueError("Duplicate or unsupported line/driver")
        if year_end != END.isoformat() or not date.fromisoformat(available) <= as_of <= date.fromisoformat(expiry):
            raise ValueError("Wrong year, expired or unavailable judgement")
        if status not in ("scenario", "approved") or (rows and status != rows[0]["status"]):
            raise ValueError("Use one status per run: scenario or approved")
        if not re.fullmatch(r"[+-]?\d{1,4}(?:\.\d{1,4})?", pct) or Decimal(pct) < -100:
            raise ValueError("Growth must be a finite percent >= -100, up to four digits each side")
        rates[line, key] = Decimal(pct) / 100
        rows.append(dict(zip(HEADER, row)))
    if not rows:
        raise ValueError("No assumptions provided; omit --assumptions for a flat baseline")
    return rates, rows


def scenario(base, rates):
    selected = {}
    for line, a in base.items():
        if line == "pc_total":
            continue

        def change(key):
            value = getattr(a, key)
            return None if value is None else value * (1 + rates.get((line, key), ZERO))

        selected[line] = Account(change("premium"), change("claims_lae"), change("expenses"))
    selected["pc_total"] = aggregate(selected)
    return selected


def bridge(label, start, finish):
    for line, a in start.items():
        b = finish[line]
        premium = None if a.premium is None else b.premium - a.premium
        loss = a.claims_lae - b.claims_lae
        expenses = None if a.expenses is None else a.expenses - b.expenses
        residual = b.result - a.result - (premium or ZERO) - loss - (expenses or ZERO)
        if residual:
            raise ValueError("Unexplained underwriting movement")
        yield (label, line, a.result, premium, loss, expenses, b.result, residual,
               b.premium, b.claims_lae, b.expenses, b.margin_pct)


def run(filing, out, as_of, assumptions=None):
    raw = filing.read_bytes()
    history, audit = read_filing(raw)
    inputs = assumptions.read_bytes() if assumptions is not None else None
    rates, reviews = selections(inputs, as_of)
    plan = scenario(history[2025], rates)
    status = reviews[0]["status"] if reviews else "flat"
    changes = [row for y in YEARS[1:] for row in bridge(f"{y-1}_to_{y}", history[y-1], history[y])]
    changes.extend(bridge("2026_flat" if not reviews else f"2026_flat_to_{status}", history[2025], plan))
    manifest = {
        "basis": "AFG US GAAP segment disclosure, Note C F-14/F-15; net earned USD millions",
        "scope": "P&C underwriting only; prior years as recast in FY2025, not original vintages",
        "source": SOURCE, "filed": FILED.isoformat(), "as_of": as_of.isoformat(),
        "raw_sha256": hashlib.sha256(raw).hexdigest(), "canonical_sha256": PIN,
        "tool_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "python": sys.version.split()[0], "years": YEARS, "concepts": MEASURES,
        "baseline": "FY2025 amounts carried flat into FY2026, not a fitted forecast",
        "selection": status, "judgements": reviews,
        "assumptions_sha256": hashlib.sha256(inputs).hexdigest() if inputs is not None else None,
        "limit": "Sensitivity only; approval status supplied, not independently verified. No policy or capital data.",
    }
    out.mkdir(parents=True, exist_ok=False)

    def write(name, fields, rows):
        with (out / name).open("x", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(fields.split() if isinstance(fields, str) else fields)
            writer.writerows(rows)

    write("history.csv", "year line earned_m claims_lae_m expenses_m result_m margin_pct "
          "reported_f15_m reported_f14_m residual_m context fact_ids", audit)
    write("bridge.csv", "movement line opening_result_m earned_impact_m claims_lae_impact_m expense_impact_m "
          "closing_result_m residual_m closing_earned_m closing_claims_lae_m closing_expenses_m margin_pct", changes)
    write("assumptions-template.csv", HEADER, [])
    # Keep arbitrary rationale/evidence strings in JSON, not executable spreadsheet cells.
    write("judgements.csv", "line driver growth_pct status before_m after_m profit_impact_m",
          ((line, key, pct * 100, status, getattr(history[2025][line], key), getattr(plan[line], key),
            getattr(history[2025][line], key) * pct * (1 if key == "premium" else -1))
           for (line, key), pct in rates.items()))
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return (f"AFG P&C underwriting, USD m: FY2025 {history[2025]['pc_total'].result}; "
            f"FY2026 {status} sensitivity {plan['pc_total'].result}. Not a forecast.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--filing", type=Path, required=True, help="Original AFG FY2025 10-K iXBRL .htm")
    parser.add_argument("--out", type=Path, required=True, help="New local directory")
    parser.add_argument("--as-of", type=date.fromisoformat, default=FILED, help="YYYY-MM-DD; default filing date")
    parser.add_argument("--assumptions", type=Path, help="Optional completed CSV; omit for flat FY2026")
    args = parser.parse_args()
    try:
        print(run(args.filing, args.out, args.as_of, args.assumptions))
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
