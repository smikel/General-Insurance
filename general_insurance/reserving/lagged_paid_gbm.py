"""Test a signed one-year paid CL residual GBM on pinned CAS Schedule P lines."""
import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import hashlib
from importlib.metadata import version
import io
from math import fsum, isfinite, log1p, sqrt
from pathlib import Path
import random
import sys
from urllib.request import urlopen

from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

from .__main__ import csv_bytes, immutable_write, json_bytes
from .core import SOURCE_UNIT, numeric

SOURCE = "https://www.casact.org/publications-research/research/research-resources/loss-reserving-data-pulled-naic-schedule-p"
ROOT = "https://www.casact.org/sites/default/files/2026-03/"
LINES = {
    "private-auto": ("Private passenger auto", "ppauto_pos98-07%20%281%29.csv", 1026762,
                     "6e838f1e44c67218133ef1c8e28ca2b34b9f21ba4ee94de408c412638f798d96", True),
    "workers-comp": ("Workers' compensation", "wkcomp_pos_98-07.csv", 907835,
                     "8d0b02bed0939e932f9078f65266e9a398f580f90e5227cde053dd5b520affef", True),
    "medical-malpractice": ("Medical malpractice, claims made", "medmal_pos_98-07.csv", 246302,
                            "50ea237914797562661b82996765e40b1fd09784a63130463bbd4972f74dbba3", False),
}
TUNING, FINAL = (2004, 2005, 2006), 2007
ORIGINS, OPEN_AGES = range(1998, 2008), range(1, 7)
CL, BASE, RECENT = "paid_cl", "gbm_current_paid", "gbm_recent_paid"
MODELS = (CL, BASE, RECENT)
SCALE_FLOOR = 100.
MIN_OWN_LINKS, MIN_PEER_ENTITIES = 3, 5
MIN_TRAIN_ROWS, MIN_TRAIN_ENTITIES = 100, 10
MATERIAL, SEED, DRAWS = .005, 815, 400
CONFIG = {"loss": "absolute_error", "max_iter": 65, "learning_rate": .05, "min_samples_leaf": 30,
          "l2_regularization": 1., "max_bins": 64, "random_state": SEED, "early_stopping": False}
GRID = {"compact": {"max_depth": 2, "max_leaf_nodes": 3}, "shallow": {"max_depth": 3, "max_leaf_nodes": 7}}
FEATURES = ("opening_development_age", "log1p_opening_paid", "prior_development_increment_over_opening_scale", "anchor_cl_link")
ADDED = "older_origin_same_age_cash_over_its_opening_scale"


@dataclass(frozen=True)
class Cell:
    entity: str
    origin: int
    age: int
    paid: float

    @property
    def calendar(self):
        return self.origin + self.age - 1

    @property
    def key(self):
        return self.entity, self.origin, self.age


@dataclass(frozen=True)
class Anchor:
    cell: Cell
    scale: float
    x: tuple[float, ...]
    older_link: float
    factor_source: str
    cl: float


def read_source(line, path=None):
    _, name, size, digest, _ = LINES[line]
    if path is not None:
        with path.open("rb") as handle:
            raw = handle.read(size + 1)
    else:
        with urlopen(ROOT + name, timeout=45) as handle:
            raw = handle.read(size + 1)
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Source differs from the pinned CAS release for this line")
    return raw


def parse_paid(raw):
    fields = {"GRCODE", "AccidentYear", "DevelopmentYear", "DevelopmentLag", "CumPaidLoss"}
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    if not rows.fieldnames or len(set(rows.fieldnames)) != len(rows.fieldnames) or not fields <= set(rows.fieldnames):
        raise ValueError("Source does not have the original paid triangle columns")
    out = {}
    for row in rows:
        entity = row["GRCODE"]
        origin, age, calendar = (int(row[k]) for k in ("AccidentYear", "DevelopmentLag", "DevelopmentYear"))
        if (None in row or not entity or not entity.isascii() or not entity.isdecimal()
                or origin not in ORIGINS or not 1 <= age <= 10 or calendar != origin + age - 1):
            raise ValueError("Invalid original paid row or calendar identity")
        c = Cell(entity, origin, age, numeric(row["CumPaidLoss"], "cumulative paid"))
        if c.key in out:
            raise ValueError("Duplicate paid entity/origin/age row")
        out[c.key] = c
    if not out:
        raise ValueError("No paid triangle data")
    return out


def cut(cells, year):
    return {key: row for key, row in cells.items() if row.calendar <= year}


def make_anchors(visible, year):
    if any(c.calendar > year for c in visible.values()):
        raise ValueError("Anchor features cannot read after their valuation")
    own, peers = defaultdict(list), defaultdict(dict)
    for _, row in sorted(visible.items()):
        if row.age in OPEN_AGES and row.paid > 0:
            after = visible.get((row.entity, row.origin, row.age + 1))
            if after is not None:
                own[row.entity, row.age].append((row.paid, after.paid))
    for (entity, age), links in own.items():
        peers[age][entity] = tuple(fsum(values[n] for values in links) for n in (0, 1))
    peer_total = {a: (len(p), fsum(v[0] for v in p.values()), fsum(v[1] for v in p.values())) for a, p in peers.items()}
    anchors, reasons = {}, Counter()
    for _, row in sorted(visible.items()):
        if row.calendar != year or row.age not in OPEN_AGES:
            continue
        if row.paid < 0:
            reasons["negative_opening_paid"] += 1
            continue
        links = own.get((row.entity, row.age), ())
        opening, closing = peers[row.age].get(row.entity, (0., 0.))
        if len(links) >= MIN_OWN_LINKS and opening > 0 and closing > 0:
            factor, kind = closing / opening, "own"
        else:
            n, a, b = peer_total.get(row.age, (0, 0., 0.))
            if n - bool(links) < MIN_PEER_ENTITIES or a - opening <= 0 or b - closing <= 0:
                reasons["unsupported_cl_link"] += 1
                continue
            factor, kind = (b - closing) / (a - opening), "other_entities"
        scale = max(row.paid, SCALE_FLOOR)
        p = visible.get((row.entity, row.origin, row.age - 1))
        step = (row.paid - p.paid) / scale if p is not None else float("nan")
        old = visible.get((row.entity, row.origin - 1, row.age))
        old_next = visible.get((row.entity, row.origin - 1, row.age + 1))
        recent = ((old_next.paid - old.paid) / max(old.paid, SCALE_FLOOR)
                  if old is not None and old_next is not None and old.paid >= 0 else float("nan"))
        features = (float(row.age), log1p(row.paid), step, factor)
        anchors[row.key] = Anchor(row, scale, features, recent, kind, row.paid * (factor - 1.))
    return anchors, reasons


def training_data(visible, year):
    if any(c.calendar > year for c in visible.values()):
        raise ValueError("Training cannot read a paid cell past its valuation")
    historical = []
    for anchor_year in range(min(ORIGINS), year):
        anchors, _ = make_anchors(cut(visible, anchor_year), anchor_year)
        for _, a in sorted(anchors.items()):
            c = a.cell
            next_paid = visible.get((c.entity, c.origin, c.age + 1))
            if next_paid is not None:
                historical.append((a, next_paid.calendar, next_paid.paid - c.paid))
    if len(historical) < MIN_TRAIN_ROWS or len({a.cell.entity for a, _, _ in historical}) < MIN_TRAIN_ENTITIES:
        raise ValueError("Insufficient nested chronological residual training support")
    if any(to != a.cell.calendar + 1 or to > year for a, to, _ in historical):
        raise ValueError("Bad dated label in GBM residual training")
    return historical


def forecast(visible, year, shapes):
    past = training_data(visible, year)
    latest, reasons = make_anchors(visible, year)
    if not latest:
        raise ValueError("No one-year paid forecast cohort")
    anchors = list(latest.values())
    values = {(name, k): {CL: a.cl} for name in shapes for k, a in latest.items()}
    train_residual = [(signed - a.cl) / a.scale for a, _, signed in past]
    weights = [sqrt(a.scale) for a, _, _ in past]
    for name, modes in shapes.items():
        for method in modes:
            def point(a):
                return (*a.x, a.older_link) if method == RECENT else a.x
            gbm = HistGradientBoostingRegressor(**(CONFIG | GRID[name]))
            gbm.fit([point(a) for a, _, _ in past], train_residual, sample_weight=weights)
            for a, estimate in zip(anchors, gbm.predict([point(a) for a in anchors]), strict=True):
                cash = a.cl + a.scale * float(estimate)
                if not isfinite(cash):
                    raise ValueError("Non-finite incremental cash estimate")
                values[name, a.cell.key][method] = cash
    age_count = Counter(a.cell.age for a, _, _ in past)
    audit = {"training_rows": len(past), "training_entities": len({a.cell.entity for a, _, _ in past}),
             "training_signed_negative_labels": sum(p < 0 for _, _, p in past), "last_label_calendar": max(y for _, y, _ in past),
             "training_recent_feature_available": sum(isfinite(a.older_link) for a, _, _ in past),
             **{f"training_age_{a}": age_count[a] for a in OPEN_AGES},
             "forecast_records": len(latest), "own_cl_records": sum(a.factor_source == "own" for a in anchors),
             "peer_cl_records": sum(a.factor_source == "other_entities" for a in anchors),
             "forecast_recent_feature_available": sum(isfinite(a.older_link) for a in anchors),
             "negative_opening_paid": reasons["negative_opening_paid"],
             "unsupported_cl_link": reasons["unsupported_cl_link"]}
    return latest, values, audit


def assessment(cells, year, latest, values, shape):
    actual = {}
    current_missing = 0
    for _, after in sorted(cells.items()):
        if after.calendar != year + 1 or after.age - 1 not in OPEN_AGES:
            continue
        key = after.entity, after.origin, after.age - 1
        opening = cells.get(key)
        if opening is None:
            current_missing += 1
        else:
            actual[key] = after.paid - opening.paid
    matched = [(a, actual[key], values[shape, key]) for key, a in latest.items() if key in actual]
    if not matched:
        raise ValueError("No matched cash available for assessment")
    abs_m = fsum(abs(cash) for _, cash, _ in matched)
    abs_all = fsum(abs(cash) for cash in actual.values())
    cov = {"all_observed_within_ages": len(actual), "all_abs_paid_cash": abs_all,
           "matched": len(matched), "matched_abs_paid_cash": abs_m,
           "matched_abs_share": abs_m / abs_all if abs_all else None,
           "closing_cells_without_opening": current_missing,
           "forecast_rows_without_actual": len(latest) - len(matched),
           "matched_zero_opening_rows": sum(a.cell.paid == 0 for a, _, _ in matched)}
    return matched, cov


def metrics(rows, models, subset):
    actual = fsum(cash for _, cash, _ in rows)
    absolute = fsum(abs(cash) for _, cash, _ in rows)
    report = []
    for model in models:
        errors = [values[model] - cash for _, cash, values in rows]
        report.append({"cohort": subset, "model": model, "matched": len(rows),
                       "matched_entities": len({a.cell.entity for a, _, _ in rows}), "actual_cash": actual,
                       "abs_actual_cash": absolute, "expected_cash": fsum(v[model] for _, _, v in rows),
                       "negative_actual_increments": sum(v < 0 for _, v, _ in rows),
                       "negative_forecast_increments": sum(v[model] < 0 for _, _, v in rows),
                       "predicted_negative_closing": sum(a.cell.paid + v[model] < 0 for a, _, v in rows),
                       "signed_error": fsum(errors), "absolute_error": fsum(abs(e) for e in errors),
                       "wape": fsum(abs(e) for e in errors) / absolute if absolute else None})
    return report


def trials(rows, comparator, variant):
    totals = defaultdict(list)
    for a, cash, v in rows:
        totals[a.cell.entity].append((abs(v[comparator] - cash) - abs(v[variant] - cash), abs(cash)))
    group = [tuple(fsum(x[j] for x in totals[k]) for j in (0, 1)) for k in sorted(totals)]
    rng, differences = random.Random(SEED), []
    for _ in range(DRAWS):
        sampled = rng.choices(group, k=len(group))
        scale = fsum(x[1] for x in sampled)
        if scale:
            differences.append(fsum(x[0] for x in sampled) / scale)
    differences.sort()
    n = len(differences)
    return {"comparator": comparator, "challenger": variant,
            "wape_gain": fsum(x[0] for x in group) / fsum(x[1] for x in group),
            "conditional_lo": differences[int(.025 * (n - 1))],
            "conditional_hi": differences[int(.975 * (n - 1))],
            "entity_clusters": len(group)}


def score_all(cells):
    candidate, earlier, cache = [], [], {}
    for year in TUNING:
        shapes = {name: (BASE, RECENT) for name in GRID}
        latest, values, audit = forecast(cut(cells, year), year, shapes)
        for shape in GRID:
            m, coverage = assessment(cells, year, latest, values, shape)
            candidate.extend({"cutoff": year, "shape": shape, **r} for r in metrics(m, (CL, BASE), "all"))
            cache[year, shape] = (metrics(m, MODELS, "all"), coverage, audit)
    candidates = {}
    for shape in GRID:
        rows = [r for r in candidate if r["shape"] == shape and r["model"] == BASE]
        candidates[shape] = fsum(r["absolute_error"] for r in rows) / fsum(r["abs_actual_cash"] for r in rows)
    chosen = min(GRID, key=lambda name: (candidates[name], list(GRID).index(name)))
    coverage, support = [], []
    for year in TUNING:
        scores, cov, audit = cache[year, chosen]
        earlier.extend({"cutoff": year, "stage": "tuning", **r} for r in scores)
        coverage.append({"cutoff": year, **cov})
        support.append({"cutoff": year, **audit})

    latest, values, audit = forecast(cut(cells, FINAL), FINAL, {chosen: (BASE, RECENT)})
    m, cov = assessment(cells, FINAL, latest, values, chosen)
    coverage.append({"cutoff": FINAL, **cov})
    support.append({"cutoff": FINAL, **audit})
    primary = metrics(m, MODELS, "all")
    by_entity = defaultdict(list)
    for a, cash, _ in m:
        by_entity[a.cell.entity].append(abs(cash))
    biggest = min(by_entity, key=lambda k: (-fsum(by_entity[k]), k))
    scopes = [("ages_1_2", lambda a: a.cell.age <= 2), ("ages_3_4", lambda a: 3 <= a.cell.age <= 4),
              ("ages_5_6", lambda a: a.cell.age >= 5), ("zero_paid_opening", lambda a: a.cell.paid == 0),
              ("positive_paid_opening", lambda a: a.cell.paid > 0), ("omit_largest_absolute_cash_entity", lambda a: a.cell.entity != biggest)]
    final = primary + [r for scope, take in scopes for r in metrics([row for row in m if take(row[0])], MODELS, scope)]
    comparisons = [trials(m, left, right) for left, right in ((CL, BASE), (CL, RECENT), (BASE, RECENT))]
    for pair in comparisons:
        by_year = {(r["cutoff"], r["model"]): r["wape"] for r in earlier}
        pair["earlier_wins"] = sum(by_year[y, pair["challenger"]] < by_year[y, pair["comparator"]] for y in TUNING)
        margin = MATERIAL if pair["comparator"] == CL else 0.
        pair["meets_local_research_gate"] = (pair["wape_gain"] >= margin and pair["conditional_lo"] > 0
                                             and pair["earlier_wins"] >= 2)
    tables = {"tuning_grid": candidate, "scores": earlier + [{"cutoff": FINAL, "stage": "fixed_final", **r} for r in final],
              "coverage": coverage, "training_support": support, "final_paired": comparisons}
    return tables, chosen, candidates


def report(line, tables, chosen):
    title, _, _, _, repeat = LINES[line]
    text = [f"# {title}: paid CL residual GBM", "",
            ("Repeat final cash diagonal (previously used by the project); different model and matching rules." if repeat else
             "Separate line not previously scored by this project. The same-calendar insurers can overlap other lines."),
            "", f"The pre-2008 checks selected **{chosen}**, without consulting the final outcome.",
            "Cash is in native source units. Same rows for all models; signed payments are retained.", "",
            "| Valuation | Matched rows | Actual paid | Paid CL WAPE | Current-paid GBM WAPE | Recent-paid GBM WAPE |",
            "|---|---:|---:|---:|---:|---:|"]
    for year in (*TUNING, FINAL):
        one = {r["model"]: r for r in tables["scores"] if r["cutoff"] == year and r["cohort"] == "all"}
        cells = " | ".join(f"{one[m]['wape']:.2%}" for m in MODELS)
        text.append(f"| {year} | {one[CL]['matched']:,} | {one[CL]['actual_cash']:,.0f} | {cells} |")
    final = {r["model"]: r for r in tables["scores"] if r["stage"] == "fixed_final" and r["cohort"] == "all"}
    text += ["", "## Frozen 2008 cash: total and stability", "",
             "| Model | Expected paid | Signed error | WAPE without largest actual-cash entity |",
             "|---|---:|---:|---:|"]
    for name in MODELS:
        om = next(r for r in tables["scores"] if r["stage"] == "fixed_final" and
                  r["cohort"] == "omit_largest_absolute_cash_entity" and r["model"] == name)
        text.append(f"| {name} | {final[name]['expected_cash']:,.1f} | {final[name]['signed_error']:+,.1f} | {om['wape']:.2%} |")
    text += ["", "| Challenger vs comparator | Final WAPE gain | Conditional paired 95% interval | Earlier wins |",
             "|---|---:|---:|---:|"]
    for r in tables["final_paired"]:
        text.append(f"| {r['challenger']} vs {r['comparator']} | {100*r['wape_gain']:+.3f} pp | "
                    f"[{100*r['conditional_lo']:+.3f}, {100*r['conditional_hi']:+.3f}] pp | {r['earlier_wins']}/3 |")
    cov, data = tables["coverage"][-1], tables["training_support"][-1]
    text += ["", f"Coverage: {cov['matched']}/{cov['all_observed_within_ages']} matched origins, "
             f"{cov['matched_abs_share']:.2%} of observed absolute cash at ages 1–6. "
             f"The extra history feature was observable on {data['forecast_recent_feature_available']}/{data['forecast_records']} "
             "final forecast rows. Intervals resample insurers with fixed forecasts, not future periods.", "",
             "## Research verdict", ""]
    supported = [r["challenger"] for r in tables["final_paired"]
                 if r["comparator"] == CL and r["meets_local_research_gate"]]
    if supported:
        label = ", ".join(supported)
        text.append(f"Passes the fixed CL research screen on this {'repeated' if repeat else 'separate-line'} holdout: {label}. "
                    "This is a reason to test again, not an adoption decision.")
    else:
        text.append("No challenger clears the fixed research screen versus CL on this holdout.")
    incremental = tables["final_paired"][-1]["meets_local_research_gate"]
    text.append("The extra prior same-age payment feature clears the local ablation screen." if incremental else
                "The extra prior same-age payment feature does not clear the local ablation screen.")
    text += ["", "Earlier folds share history and are retrospective; no model change, causation, "
             "ultimate reserve, or real-time vintage replay is implied.", "",
             f"[Schedule P data accessed from the CAS page, compiled for CAS by S&P Global Market Intelligence]({SOURCE})."]
    return ("\n".join(text) + "\n").encode()


def run(line, out, source=None):
    cells = parse_paid(read_source(line, source))
    with threadpool_limits(limits=1):
        tables, chosen, candidates = score_all(cells)
    outputs = {f"{k}.csv": csv_bytes(v) for k, v in tables.items()}
    outputs["REPORT.md"] = report(line, tables, chosen)
    title, name, size, digest, repeat = LINES[line]
    code = (Path(__file__), Path(__file__).with_name("__main__.py"), Path(__file__).with_name("core.py"))
    manifest = {"schema": "gi-lagged-paid-gbm-v1", "line": title, "release": "CAS December 2025 Schedule P",
                "source": ROOT + name, "source_sha256": digest, "source_bytes": size, "source_unit": SOURCE_UNIT,
                "source_citation": SOURCE, "source_compiler": "S&P Global Market Intelligence for CAS",
                "source_paid_rows": len(cells), "repeat_final_diagonal_in_project": repeat,
                "code_sha256": hashlib.sha256(b"\x00".join(p.read_bytes() for p in code)).hexdigest(),
                "opening_ages": list(OPEN_AGES), "tuning_valuations": TUNING, "latest_tuning_outcome": TUNING[-1] + 1,
                "fixed_final_valuation": FINAL, "scored_cash_calendar": FINAL + 1,
                "settings_base": CONFIG, "candidate_settings": GRID, "tuning_wape": candidates,
                "chosen_shape": chosen, "material_wape_difference": MATERIAL,
                "features_current": FEATURES, "additional_recent_feature": ADDED,
                "cash_scale_floor_source_units": SCALE_FLOOR, "fit_weight": "sqrt(anchor_scale)",
                "target": "signed actual next-year paid increment minus contemporaneous paid CL, divided by anchor scale",
                "base_link": f"volume-weighted own with {MIN_OWN_LINKS} complete pairs, else {MIN_PEER_ENTITIES} other entities",
                "calendar_rules": "predict using only labelled paid dates through anchor; fit only with next calendar through valuation",
                "unused": "earned premium, incurred, case, bulk, reserve, insurer IDs as predictors; no invented ultimate",
                "bootstrap_entities": DRAWS, "bootstrap_seed": SEED,
                "runtime": {p: version(p) for p in ("numpy", "scipy", "scikit-learn", "threadpoolctl")}}
    outputs["run_manifest.json"] = json_bytes(manifest)
    dest = out / f"lagged_paid_gbm_{line}" / hashlib.sha256(outputs["run_manifest.json"]).hexdigest()
    immutable_write(dest, outputs)
    return dest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--line", choices=LINES, default="medical-malpractice")
    parser.add_argument("--input", type=Path, help="Unchanged official CSV; default is the pin from CAS.")
    parser.add_argument("--out", type=Path, default=Path("runs/reserving"))
    args = parser.parse_args(argv)
    try:
        print(f"Paid CL residual GBM: {run(args.line, args.out, args.input)}")
    except (OSError, ValueError) as exc:
        print(f"Paid GBM benchmark stopped: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
