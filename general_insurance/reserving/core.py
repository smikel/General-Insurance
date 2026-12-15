"""Deterministic, finite-horizon Schedule P valuation research."""
import csv
import hashlib
import io
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

AS_OF = "2007-12-31"
RELEASE = "CAS Schedule P December 2025 release, commercial auto"
URL = "https://www.casact.org/sites/default/files/2026-03/comauto_pos_98-07.csv"
SHA = "5012bd4c9048e300669e2f4fc915850449099e159481b4c3349b574f6f00afe1"
SOURCE_UNIT = "source monetary units (currency USD; scale not verified)"
FIELDS = ("GRCODE", "AccidentYear", "DevelopmentYear", "DevelopmentLag",
          "CumPaidLoss", "IncurredLosses", "EarnedPremNet")
MODELS = ("paid_cl", "paid_bf", "reported_cl", "reported_bf")
RECTANGLE = frozenset((y, lag) for y in range(1998, 2008) for lag in range(1, 11))


@dataclass(frozen=True)
class Cell:
    year: int
    lag: int
    calendar: int
    paid: float
    reported: float
    premium: float
    bulk: float | None = None


@dataclass(frozen=True)
class Indication:
    entity: str
    year: int
    model: str
    latest: float
    paid: float
    premium: float
    age: int
    cdf: float
    next_factor: float
    elr: float | None
    endpoint: int = 10

    def projected(self, elr=None, tail=1.0):
        cdf = self.cdf * tail
        if self.elr is None:
            return self.latest * cdf
        return self.latest + self.premium * (self.elr if elr is None else elr) * (1 - 1 / cdf)

    def next_emergence(self):
        if self.age >= self.endpoint:
            return None
        if self.elr is None:
            return self.latest * (self.next_factor - 1)
        return self.premium * self.elr * (self.next_factor - 1) / self.cdf


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def numeric(value, label):
    try:
        amount = float(Decimal(value))
    except (InvalidOperation, OverflowError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {label}") from exc
    if not math.isfinite(amount):
        raise ValueError(f"Non-finite {label}")
    return amount


def parse(raw):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames) or not set(FIELDS).issubset(reader.fieldnames):
        raise ValueError("Unexpected CAS commercial auto CSV header")
    grouped = defaultdict(dict)
    for line_no, row in enumerate(reader, start=2):
        try:
            code = row["GRCODE"]
            year, lag, calendar = (int(row[k]) for k in ("AccidentYear", "DevelopmentLag", "DevelopmentYear"))
            if None in row or not code or not code.isascii() or not code.isdecimal():
                raise ValueError("Malformed row or nonnumeric GRCODE")
            if (year, lag) not in RECTANGLE or calendar != year + lag - 1:
                raise ValueError("Unexpected origin, development or calendar identity")
            if (year, lag) in grouped[code]:
                raise ValueError("Duplicate entity-origin-lag")
            paid, reported, premium = (numeric(row[k], k) for k in FIELDS[-3:])
            bulk = numeric(row["BulkLoss"], "BulkLoss") if row.get("BulkLoss") not in (None, "") else None
        except (ValueError, TypeError) as exc:
            raise ValueError(f"CAS row {line_no}: {exc}") from exc
        grouped[code][year, lag] = Cell(year, lag, calendar, paid, reported, premium, bulk)
    if not grouped:
        raise ValueError("No CAS observations")
    return dict(grouped)


def freeze(grouped, cutoff=2007):
    """Return independent training and scoring maps. Eligibility uses structure only."""
    train, score, populations = {}, {}, []
    for code, grid in sorted(grouped.items()):
        visible = {key: c for key, c in sorted(grid.items()) if c.calendar <= cutoff}
        withheld = {key: c for key, c in sorted(grid.items()) if c.calendar > cutoff}
        complete = grid.keys() == RECTANGLE
        populations.append({"entity": code, "cells": len(grid), "fit_cells": len(visible),
                            "holdout_cells": len(withheld), "complete_rectangle": complete,
                            "exclusion": "" if complete else "incomplete source rectangle"})
        if complete:
            train[code], score[code] = visible, withheld
    return train, score, populations


def development(grid, attribute, endpoint=10):
    """The configured volume-weighted model rejects unsuitable aggregate factors."""
    factors, audit = {}, []
    for lag in range(1, endpoint):
        pairs = [(getattr(grid[y, lag], attribute), getattr(grid[y, lag + 1], attribute))
                 for y in range(1998, 2008) if (y, lag) in grid and (y, lag + 1) in grid]
        denominator, numerator = (math.fsum(a[i] for a in pairs) for i in (0, 1))
        factor = numerator / denominator if denominator > 0 else None
        accepted = factor is not None and math.isfinite(factor) and factor >= 1.0
        audit.append({"lag": lag, "pairs": len(pairs), "numerator": numerator,
                      "denominator": denominator, "factor": factor,
                      "accepted": accepted, "negative_increments": sum(b < a for a, b in pairs)})
        if accepted:
            factors[lag] = factor
    return factors, audit


def peer_elr(training, entity, attribute, endpoint=10, pool_mature=False):
    """Leave the entity out of its prior; only the supplied visible cells may contribute."""
    origins = range(1998, 2008) if pool_mature else (1998,)
    peers = [(code, getattr(cell, attribute), cell.premium)
             for code, other in sorted(training.items()) if code != entity
             for origin in origins if (cell := other.get((origin, endpoint))) is not None
             and cell.premium > 0 and getattr(cell, attribute) >= 0]
    groups = len({code for code, _, _ in peers})
    return ((math.fsum(a for _, a, _ in peers) / math.fsum(b for _, _, b in peers))
            if groups >= 2 else None, groups)


def fit(training, *, endpoint=10, as_of=AS_OF, pool_mature=False):
    indications, factors_out, priors, exceptions, reconciliations = [], [], [], [], []
    for entity, grid in sorted(training.items()):
        latest = {y: max((c for c in grid.values() if c.year == y), key=lambda c: c.lag)
                  for y in sorted({c.year for c in grid.values()})}
        for attr in ("paid", "reported"):
            factors, audit = development(grid, attr, endpoint)
            factors_out.extend({"entity": entity, "measure": attr, **row} for row in audit)
            prior, n = peer_elr(training, entity, attr, endpoint, pool_mature)
            priors.append({"entity": entity, "measure": attr, "peer_groups": n, "elr": prior,
                           "prior_origin": "all mature visible" if pool_mature else 1998,
                           "prior_lag": endpoint, "available_as_of": as_of})
            for year, c in latest.items():
                v = getattr(c, attr)
                reconciliations.append({"entity": entity, "origin": year, "measure": attr,
                                        "lag": c.lag, "paid": c.paid, "reported": c.reported,
                                        "reported_minus_paid": c.reported - c.paid, "observed": v,
                                        "earned_premium_net": c.premium, "calendar": c.calendar})
                for mode in ("cl", "bf"):
                    model = f"{attr}_{mode}"
                    missing = [j for j in range(c.lag, endpoint) if j not in factors]
                    reason = ("negative current cumulative value" if v < 0 else
                              f"undefined or unsupported development factors at {missing}" if missing else
                              "BF requires positive net premium and an eligible peer prior"
                              if mode == "bf" and (c.premium <= 0 or prior is None) else "")
                    if reason:
                        exceptions.append({"entity": entity, "origin": year, "model": model, "reason": reason})
                        continue
                    indications.append(Indication(entity, year, model, v, c.paid, c.premium, c.lag,
                                                  math.prod(factors[j] for j in range(c.lag, endpoint)),
                                                  factors.get(c.lag, 1.0),
                                                  (prior or 0.0) if mode == "bf" else None, endpoint))
    return indications, factors_out, priors, exceptions, reconciliations


def score_backtest(indications, withheld):
    rows = []
    for i in indications:
        if i.age >= 10:
            continue
        grid = withheld[i.entity]
        actual_last = grid[i.year, 10]
        actual_next = grid[i.year, i.age + 1]
        measure = i.model.split("_")[0]
        candidates = [
            ("age10_unpaid_proxy_" + measure, i.projected() - i.paid,
             getattr(actual_last, measure) - i.paid),
            ("next_year_cash_paid" if measure == "paid" else "next_year_reported_emergence",
             i.next_emergence(), getattr(actual_next, measure) - i.latest),
        ]
        # Compare the reported-based unpaid estimate against the same actual
        # cash target as paid-based indications, but label as a common cash target.
        if measure == "reported":
            candidates.append(("age10_unpaid_proxy_paid", i.projected() - i.paid,
                               actual_last.paid - i.paid))
        for target, projected, actual in candidates:
            rows.append({"entity": i.entity, "origin": i.year, "lag_at_cutoff": i.age,
                         "model": i.model, "target": target, "projected": projected, "actual": actual,
                         "error": projected - actual})
    return rows


def matched_metrics(scores):
    pairs = defaultdict(dict)
    for row in scores:
        key = (row["entity"], row["origin"], row["target"])
        pairs[key][row["model"]] = row
    compare = defaultdict(list)
    for (_, _, target), versions in sorted(pairs.items()):
        for label, models in (
            ("paid_cl_vs_paid_bf", ("paid_cl", "paid_bf")),
            ("reported_cl_vs_reported_bf", ("reported_cl", "reported_bf")),
            ("paid_cl_vs_pce", ("paid_cl", "paid_pce")),
            ("paid_cl_bf_pce_common", ("paid_cl", "paid_bf", "paid_pce")),
            ("all_methods_common_paid_target", MODELS),
        ):
            if set(models).issubset(versions):
                for model in models:
                    compare[label, target, model].append(versions[model])
    metrics = []
    for (pair, target, model), rows in sorted(compare.items()):
        error = math.fsum(r["error"] for r in rows)
        ae = math.fsum(abs(r["error"]) for r in rows)
        denominator = math.fsum(abs(r["actual"]) for r in rows)
        metrics.append({"pair": pair, "target": target, "model": model,
                        "groups": len({r["entity"] for r in rows}), "matched_n": len(rows),
                        "bias_total": error, "absolute_error": ae, "abs_actual_total": denominator,
                        "wape": ae / denominator if denominator else None,
                        "mae": ae / len(rows)})
    return metrics
