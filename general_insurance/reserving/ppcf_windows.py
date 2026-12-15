"""Choose PPCF count and cash-intensity windows before opening the 1998 WC cash diagonal."""
import argparse
import csv
import hashlib
import html
import io
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from math import fsum, isfinite
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from ..ncpd_count_reserving.model import MIN_ORIGINS
from .__main__ import csv_bytes, immutable_write, json_bytes

DOI = "https://doi.org/10.66573/001c.127635"
PAPER = ("https://variancejournal.org/article/"
         "127635-an-empirical-investigation-of-the-value-of-claim-closure-count-information-to-loss-reserving")
CAS = "https://www.casact.org/sites/default/files/2021-04/wkcomp_pos.csv"
PAPER_SHA = "4c494c7f0767605818bf7e7ec84ca4ffdecdb3bd7befa8735e8200c340cc1a6d"
CAS_SHA = "4c2e23e3dd0edb2a1f3b3434252fa7f19c7bf62c862575c9b0bb87c3ff8606f2"
CAS_SIZE = 926_241
PROTOCOL_SHA = "2ec251058c4dc1b0fee41ad1726eb069287e4b29a0b74941254a2ed5b6a2f9c6"
PAPER_CODES = (671, 723, 1538, 1694, 1767, 3360, 4731, 4740, 38733)
CODES = (671, 1538, 1767, 38733)
FIRST, FINAL = 1988, 1997
INNER = (1994, 1995, 1996)
AGES = (1, 2, 3, 4)
WINDOWS = ("full", "latest_three")
METHODS = ("paid_cl", "fixed_ppcf", "selected_ppcf")
MIN_COVERAGE, MIN_GAIN, MAX_BIAS_COST = .90, .01, .02
UNIT = "nominal USD thousands"
TITLES = ("Amount of Paid Losses During Development Year ($000)",
          "Number of Claims Reported During Development Year",
          "Number of Claims Finalized During Development Year")


@dataclass(frozen=True)
class Flow:
    code: int
    origin: int
    age: int
    paid: int
    reports: int
    closures: int

    @property
    def calendar(self):
        return self.origin + self.age - 1


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def acquire(path, url, limit):
    if path is None:
        request = Request(url, headers={"User-Agent": "General-Insurance PPCF research benchmark/1.0"})
        with urlopen(request, timeout=45) as fh:
            data = fh.read(limit + 1)
    else:
        with path.open("rb") as fh:
            data = fh.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Source exceeds the pinned input size limit")
    return data


def appendix(raw):
    """Parse only the 27 labelled Appendix A tables; content hash ignores surrounding HTML."""
    table_pat = (r"<h4\b[^>]*>A\.([123])\.([1-9])\.\s*Company #([0-9]+)</h4>"
                 r"\s*<div[^>]*>\s*<table\b[^>]*>(.*?)</table>")
    tables = {}
    for sec, ordinal, code, table in re.findall(table_pat, raw.decode("utf-8"), re.S):
        section, idx, code = int(sec), int(ordinal), int(code)
        if code != PAPER_CODES[idx - 1] or (section, code) in tables:
            raise ValueError("Unexpected or repeated Appendix A table")
        rows = [
            [html.unescape(re.sub(r"<[^>]+>", "", val)).strip().replace("−", "-")
             for val in re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.S)]
            for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table, re.S)
        ]
        if (len(rows) != 12 or [" ".join(v.split()).casefold() for v in rows[0]]
                != ["accident year", TITLES[section - 1].casefold()]
                or rows[1] != [str(a) for a in range(1, 11)]):
            raise ValueError("Appendix A headings or age labels do not match the source")
        block = {}
        for year, vals in zip(range(FIRST, FINAL + 1), rows[2:], strict=True):
            end = FINAL - year + 2
            if (len(vals) != 11 or vals[0] != str(year) or any(vals[end:])
                    or not all(re.fullmatch(r"-?[0-9]+", v) for v in vals[1:end])):
                raise ValueError("Missing or non-integer Appendix A observation; not replaced with zero")
            block.update({(year, age): int(v) for age, v in enumerate(vals[1:end], 1)})
        tables[section, code] = block
    if set(tables) != {(s, g) for s in (1, 2, 3) for g in PAPER_CODES}:
        raise ValueError("Expected all 27 public Appendix A tables in the published HTML")
    canonical = [[s, g, *key, val] for (s, g), tab in sorted(tables.items()) for key, val in sorted(tab.items())]
    if digest(json.dumps(canonical, separators=(",", ":")).encode()) != PAPER_SHA:
        raise ValueError("Appendix A table fingerprint mismatch; use the pinned publisher tables")
    return tables


def cas_rows(raw):
    """Read rows by date; the caller chooses when a monetary value can be read."""
    for row in csv.DictReader(io.StringIO(raw.decode("ascii"), newline="")):
        code = int(row["GRCODE"])
        if code not in CODES:
            continue
        origin, calendar, age = map(int, (row["AccidentYear"], row["DevelopmentYear"], row["DevelopmentLag"]))
        if calendar != origin + age - 1 or not FIRST <= origin <= FINAL or not 1 <= age <= 10:
            raise ValueError("Accident year, development age and paid calendar do not reconcile")
        yield code, origin, age, calendar, row


def align(tables, raw):
    if len(raw) != CAS_SIZE or digest(raw) != CAS_SHA:
        raise ValueError("CAS workers’ compensation CSV does not match the pinned 1988–97 vintage")
    visible, codes_seen = {}, set()
    for code, origin, age, year, row in cas_rows(raw):
        codes_seen.add(code)
        if year > FINAL:
            continue  # values from the test diagonal are not opened
        key = code, origin, age
        if key in visible:
            raise ValueError("Duplicated CAS visible paid cell")
        visible[key] = int(row["CumPaidLoss_D"])
    if codes_seen != set(CODES) or len(visible) != 220:
        raise ValueError("Pinned overlap must contain four complete visible triangles")
    triangle, receipts = {}, []
    for code in CODES:
        paid, reported, closures = (tables[s, code] for s in (1, 2, 3))
        for (origin, age), value in paid.items():
            opening = visible[code, origin, age - 1] if age > 1 else 0
            if visible[code, origin, age] - opening != value:
                raise ValueError(f"Visible paid cells do not reconcile exactly for CAS code {code}")
            triangle[code, origin, age] = Flow(code, origin, age, value, reported[origin, age], closures[origin, age])
        receipts.append({"code": code, "first_origin": FIRST, "visible_through": FINAL, "exact_paid_cells": len(paid),
                         "signed_paid_decreases": sum(p < 0 for p in paid.values()),
                         "signed_report_count_decreases": sum(n < 0 for n in reported.values()),
                         "signed_net_closure_decreases": sum(n < 0 for n in closures.values())})
    return triangle, visible, receipts


def include(calendar, cutoff, window):
    return calendar <= cutoff and (window == "full" or calendar >= cutoff - 2)


def fit(visible, cutoff):
    """No held-out cell is accepted. Link and rate windows use the date of their observation."""
    by_code = defaultdict(dict)
    for key, x in sorted(visible.items()):
        if x.calendar > cutoff or key != (x.code, x.origin, x.age):
            raise ValueError("Miskeyed or future input to the as-of PPCF fit")
        by_code[x.code][x.origin, x.age] = x
    audit, predictions = [], []
    for code, book in sorted(by_code.items()):
        cumulative = {}
        for (origin, age), x in sorted(book.items()):
            cp, cn = cumulative[origin, age - 1] if age > 1 else (0, 0)
            cumulative[origin, age] = cp + x.paid, cn + x.closures
        for a in AGES:
            origin = cutoff - a + 1
            if (origin, a) not in cumulative:
                continue
            cp, cn = cumulative[origin, a]
            target = a + 1
            next_cells = [x for x in book.values() if x.age == target]

            def record(measure, window, chosen, numerator, denominator, support, negatives, factor):
                audit.append({"valuation": cutoff, "code": code, "opening_age": a, "assumption": measure,
                              "window": window, "visible_cells": len(chosen), "eligible_cells": support,
                              "signed_negative_cells_retained": negatives,
                              "closing_calendars": ";".join(str(x.calendar) for x in chosen),
                              "numerator": numerator, "denominator": denominator, "estimate": factor})

            def link(idx, window):
                rows = [x for x in next_cells if include(x.calendar, cutoff, window)
                        and cumulative[x.origin, a][idx] > 0]
                start = sum(cumulative[x.origin, a][idx] for x in rows)
                end = sum(cumulative[x.origin, target][idx] for x in rows)
                val = end / start if len(rows) >= MIN_ORIGINS and end > 0 else None
                record("paid_link" if idx == 0 else "net_closure_link", window, rows, end, start, len(rows),
                       sum(cumulative[x.origin, target][idx] < cumulative[x.origin, a][idx] for x in rows), val)
                return val

            def rate(window):
                rows = [x for x in next_cells if include(x.calendar, cutoff, window)]
                cash, closures = sum(x.paid for x in rows), sum(x.closures for x in rows)
                positives = sum(x.closures > 0 for x in rows)
                val = cash / closures if positives >= MIN_ORIGINS and closures > 0 else None
                record("paid_per_net_closure", window, rows, cash, closures, positives,
                       sum(x.paid < 0 or x.closures < 0 for x in rows), val)
                return val

            cl = link(0, "full")
            row = {"valuation": cutoff, "outcome_calendar": cutoff + 1, "code": code, "origin": origin,
                   "opening_age": a, "target_age": target, "opening_cumulative_paid": cp,
                   "opening_cumulative_net_closures": cn, "paid_cl": cp * (cl - 1) if cp > 0 and cl else None}
            for window in WINDOWS:
                cf = link(1, window)
                row[f"count_{window}"] = cn * (cf - 1) if cn > 0 and cf else None
                row[f"rate_{window}"] = rate(window)
            predictions.append(row)
    return predictions, audit


def choose_component(folds, component):
    """Compare full and recent on common outcomes, with delayed actual-count conditional scoring."""
    evidence = []
    for cutoff, (preds, outcomes) in sorted(folds.items()):
        all_actual, pairs = [], []
        for p in preds:
            obs = outcomes.get((p["code"], p["origin"], p["target_age"]))
            if obs is None:
                continue
            is_count = component == "count"
            actual = obs.closures if is_count else obs.paid
            all_actual.append(actual)
            f, r = (p[f"{component}_{w}"] for w in WINDOWS)
            if f is not None and r is not None:
                pairs.append((actual, f if is_count else f * obs.closures, r if is_count else r * obs.closures))
        absolute = sum(abs(x) for x in all_actual)
        matched_abs = sum(abs(y) for y, *_ in pairs)
        good_rows = len(pairs) / len(all_actual) if all_actual else 0
        good_abs = matched_abs / absolute if absolute else 0
        full = fsum(abs(f - y) for y, f, _ in pairs) / matched_abs if matched_abs else None
        recent = fsum(abs(r - y) for y, _, r in pairs) / matched_abs if matched_abs else None
        evidence.append({"component": component, "valuation": cutoff, "outcome_calendar": cutoff + 1,
                         "outcome": "net_finalisations" if component == "count" else "conditional_cash_with_actual_counts",
                         "observed_rows": len(all_actual), "matched_rows": len(pairs),
                         "matched_row_share": good_rows, "matched_abs_share": good_abs,
                         "matched_abs_actual": matched_abs, "full_wape": full, "recent_wape": recent,
                         "gain": full - recent if full is not None else None})
    gains = [row["gain"] for row in evidence if row["gain"] is not None]
    covered = len(gains) == len(INNER) and all(
        min(r["matched_row_share"], r["matched_abs_share"]) >= MIN_COVERAGE for r in evidence)
    mean_gain = fsum(gains) / len(gains) if gains else None
    wins = sum(g > 0 for g in gains)
    passed = covered and mean_gain >= MIN_GAIN and wins >= 2
    return {"component": component, "selected_window": "latest_three" if passed else "full",
            "mean_wape_gain": mean_gain, "recent_wins": wins, "matched_support": covered,
            "reason": "recent cleared thresholds" if passed else "recent did not clear all thresholds"}, evidence


def freeze(triangle):
    if any(x.calendar > FINAL for x in triangle.values()):
        raise ValueError("Selection must not receive anything from 1998 or later")
    folds, assumptions = {}, []
    for y in INNER + (FINAL,):
        preds, audit = fit({k: x for k, x in triangle.items() if x.calendar <= y}, y)
        assumptions.extend(audit)
        if y != FINAL:
            folds[y] = preds, {k: x for k, x in triangle.items() if x.calendar == y + 1}
    choices, evidence = zip(*(choose_component(folds, component) for component in ("count", "rate")), strict=True)
    cw, rw = (r["selected_window"] for r in choices)
    final = []
    for p in preds:
        fc, fr, sc, sr = p["count_full"], p["rate_full"], p[f"count_{cw}"], p[f"rate_{rw}"]
        fixed = fc * fr if fc is not None and fr is not None else None
        selected = sc * sr if sc is not None and sr is not None else None
        final.append({**p, "chosen_count_window": cw, "chosen_rate_window": rw, "fixed_ppcf": fixed,
                      "selected_ppcf": selected,
                      "count_effect_vs_fixed": (sc - fc) * fr if selected is not None and fixed is not None else None,
                      "cash_intensity_effect_vs_fixed": sc * (sr - fr) if selected is not None and fixed is not None else None})
    return final, list(choices), [r for group in evidence for r in group], assumptions


def open_outcome(raw, visible):
    """Open only the actually observed CAS 1998 diagonal."""
    outcome = {}
    for code, origin, age, year, row in cas_rows(raw):
        if year != FINAL + 1:
            continue
        key = code, origin, age
        if key in outcome or (code, origin, age - 1) not in visible:
            raise ValueError("Duplicated 1998 outcome or unavailable opening balance")
        outcome[key] = int(row["CumPaidLoss_D"]) - visible[code, origin, age - 1]
    # Expected count (only) derived from the square's age/year geometry.
    if len(outcome) != len(CODES) * 9:
        raise ValueError("The original CAS 1998 paid diagonal is incomplete")
    return outcome


def score(forecasts, outcome):
    held = []
    for p in forecasts:
        actual = outcome.get((p["code"], p["origin"], p["target_age"]))
        scores = {m: p[m] for m in METHODS}
        ok = actual is not None and all(v is not None and isfinite(v) for v in scores.values())
        held.append({"code": p["code"], "origin": p["origin"], "opening_age": p["opening_age"],
                     "target_age": p["target_age"], "outcome_calendar": FINAL + 1, "actual_paid": actual,
                     "actual_net_closures": None, "count_truth": "1998 not published",
                     **scores, "matched_for_score": ok})
    common = [r for r in held if r["matched_for_score"]]
    metrics = []
    groups = [("all", common)] + [(f"age_{a}", [r for r in common if r["opening_age"] == a]) for a in AGES]
    groups += [(f"omit_{g}", [r for r in common if r["code"] != g]) for g in CODES]
    for group, rows in groups:
        actual = sum(r["actual_paid"] for r in rows)
        denom = sum(abs(r["actual_paid"]) for r in rows)
        for m in METHODS:
            pred = fsum(r[m] for r in rows)
            wape = fsum(abs(r[m] - r["actual_paid"]) for r in rows) / denom if denom else None
            metrics.append({"group": group, "model": m, "matched_rows": len(rows), "paid_actual": actual,
                            "absolute_actual": denom, "paid_forecast": pred,
                            "signed_bias": (pred - actual) / denom if denom else None, "wape": wape})
    scoped = [p for (_, _, age), p in outcome.items() if age - 1 in AGES]
    abs_scope, abs_all = sum(abs(p) for p in scoped), sum(abs(p) for p in outcome.values())
    common_abs = sum(abs(r["actual_paid"]) for r in common)
    coverage = {"in_scope_rows": len(scoped), "matched_rows": len(common),
                "matched_row_share": len(common) / len(scoped) if scoped else 0,
                "matched_abs_scope_share": common_abs / abs_scope if abs_scope else 0,
                "matched_abs_all_observable_ages_share": common_abs / abs_all if abs_all else 0,
                "matched_codes": len({r["code"] for r in common}), "all_observable_age_rows": len(outcome),
                "negative_matched_cash": sum(r["actual_paid"] < 0 for r in common)}
    return held, metrics, coverage


def report(choices, metrics, coverage, supported):
    def fmt(x, signed=False):
        return ("—" if x is None else format(x, "+.2%" if signed else ".2%"))

    lines = ["# Workers’ compensation: count and paid-per-closure windows", "",
             "One-year historical cash, nominal US dollars in thousands. 1998 actual net closures were not published.", "",
             f"Count window: **{choices[0]['selected_window']}**; cash-intensity window: **{choices[1]['selected_window']}**. "
             "Both selected on pre-1998 diagonals.", "",
             f"**{coverage['matched_rows']}/{coverage['in_scope_rows']}** matched opening-age 1–4 observations across "
             f"{coverage['matched_codes']} portfolios; {coverage['matched_abs_scope_share']:.1%} of in-scope absolute cash "
             f"and {coverage['matched_abs_all_observable_ages_share']:.1%} of their absolute cash at all available ages.", "",
             "| Held-out result | Paid actual | Paid forecast | Signed bias | WAPE |",
             "|---|---:|---:|---:|---:|"]
    for r in metrics:
        if r["group"].startswith("omit_"):
            continue
        label = r["group"].replace("_", " ")
        lines.append(f"| {label}: {r['model']} | {r['paid_actual']:,.0f} | {r['paid_forecast']:,.0f} | "
                     f"{fmt(r['signed_bias'], True)} | {fmt(r['wape'])} |")
    lines += ["", f"Distinct recency challenger cleared the local frozen screen: **{'yes' if supported else 'no'}**.",
              "Leave-one-portfolio-out rows are score-only and do not refit anything. This small, deliberately selected "
              "research sample does not establish a new default, an ultimate reserve, or a Kaggle ranking.", "",
              f"[Matched count tables and definitions]({DOI}) · [Original paid outcome source]({CAS})"]
    return ("\n".join(lines) + "\n").encode()


def run(paper_raw, cas_raw, out):
    triangle, opening, join = align(appendix(paper_raw), cas_raw)
    forecasts, choices, trials, assumptions = freeze(triangle)
    locked = csv_bytes(forecasts)
    choice_bytes = json_bytes(choices)
    # Neither the window selector nor the final fit has seen any held-out value.
    lock_hash = digest(choice_bytes + b"\0" + locked)
    held, metrics, coverage = score(forecasts, open_outcome(cas_raw, opening))
    overall = {r["model"]: r for r in metrics if r["group"] == "all"}
    final = overall["selected_ppcf"]
    supported = (
        any(r["selected_window"] != "full" for r in choices)
        and min(coverage["matched_row_share"], coverage["matched_abs_scope_share"]) >= MIN_COVERAGE
        and final["wape"] is not None
        and all(overall[m]["wape"] - final["wape"] >= MIN_GAIN
                and abs(final["signed_bias"]) - abs(overall[m]["signed_bias"]) <= MAX_BIAS_COST
                for m in METHODS[:2])
    )
    manifest = {"schema": "gi-wc-ppcf-window-research-v1", "paper_doi": DOI, "paper_url": PAPER,
                "cas_url": CAS, "cas_bytes": CAS_SIZE, "cas_sha256": CAS_SHA, "paper_tables_sha256": PAPER_SHA,
                "predeclared_protocol_sha256": PROTOCOL_SHA, "code_sha256": digest(Path(__file__).read_bytes()),
                "freeze_sha256": lock_hash, "reported_count_observable_through": FINAL,
                "net_closure_count_observable_through": FINAL, "cash_test_calendar": FINAL + 1,
                "earlier_valuations": INNER, "opening_ages": AGES, "unit": UNIT, "coverage": coverage,
                "distinct_recency_supported": supported,
                "limitations": "Nominal published retrospective data, cash only; no post-1997 count truth or actual ultimate"}
    files = {"REPORT.md": report(choices, metrics, coverage, supported), "run_manifest.json": json_bytes(manifest),
             "source_overlap.csv": csv_bytes(join), "selected_windows.json": choice_bytes,
             "selection_folds.csv": csv_bytes(trials), "assumptions.csv": csv_bytes(assumptions),
             "frozen_forecasts.csv": locked, "holdout.csv": csv_bytes(held), "metrics.csv": csv_bytes(metrics)}
    immutable_write(out, files)
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paper-html", type=Path, help="Unchanged publisher HTML; default downloads")
    parser.add_argument("--cas-csv", type=Path, help="Unchanged pinned original CAS CSV; default downloads")
    parser.add_argument("--out", type=Path, default=Path("runs/reserving/wc-ppcf-windows"))
    args = parser.parse_args(argv)
    try:
        manifest = run(acquire(args.paper_html, PAPER, 4_000_000), acquire(args.cas_csv, CAS, CAS_SIZE), args.out)
    except (OSError, URLError, KeyError, ValueError) as exc:
        print(f"PPCF comparison stopped: {exc}", file=sys.stderr)
        return 1
    print(f"1998 paid cash: {manifest['coverage']['matched_rows']}/{manifest['coverage']['in_scope_rows']} matched "
          f"observations; see {args.out / 'REPORT.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
