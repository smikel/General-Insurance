"""Projected case estimates applied to a documented CAS Schedule P case proxy."""
import math
from collections import defaultdict

SOURCE_BASIS = (
    "CAS Schedule P Parts 2/3/4, net loss and defense and cost containment expense, "
    "same entity / accident year / development year. Case proxy = incurred minus cumulative paid "
    "minus bulk/IBNR; not separately observed claim-level case reserves."
)
SCHEDULE_P = "https://www.casact.org/publications-research/research/research-resources/loss-reserving-data-pulled-naic-schedule-p"
ACCOUNTING = "https://content.naic.org/sites/default/files/national_meeting/13_Minutes-CASTF_4.pdf#page=18"
PCE_METHOD = "https://www.qbe.com/media/qbe/apac/australia/files/realcover/20200207-independent-actuarial-report--ey.pdf#page=84"


def case_proxy(cell):
    return cell.reported - cell.paid - cell.bulk if cell.bulk is not None else None


def case_audit(training):
    for entity, grid in sorted(training.items()):
        values = [case_proxy(c) for c in grid.values()]
        seen = [v for v in values if v is not None]
        yield {"entity": entity, "visible_cells": len(values), "missing_bulk": len(values) - len(seen),
               "negative_case": sum(v < 0 for v in seen), "zero_case": sum(v == 0 for v in seen),
               "positive_case": sum(v > 0 for v in seen),
               "negative_bulk": sum(c.bulk is not None and c.bulk < 0 for c in grid.values()),
               "signed_case_total": math.fsum(seen) if seen else None}


def pce_pairs(training, endpoint):
    for entity, grid in sorted(training.items()):
        for lag in range(1, endpoint):
            for year in range(1998, 2008):
                opening, closing = grid.get((year, lag)), grid.get((year, lag + 1))
                if opening is None or closing is None:
                    continue
                old_case, new_case = case_proxy(opening), case_proxy(closing)
                reason = ("missing bulk" if old_case is None or new_case is None else
                          "nonpositive opening case" if old_case <= 0 else
                          "negative closing case" if new_case < 0 else "")
                yield lag, entity, (old_case, closing.paid - opening.paid, new_case, reason)


def pce_factors(training, endpoint):
    groups = defaultdict(dict)
    for lag, entity, pair in pce_pairs(training, endpoint):
        groups[lag].setdefault(entity, []).append(pair)
    selected, audit = defaultdict(dict), []
    for entity in sorted(training):
        for lag in range(1, endpoint):
            peers = [(peer, a, payment, case, reason) for peer, rows in groups[lag].items()
                     if peer != entity for a, payment, case, reason in rows]
            valid = [(peer, a, payment, case) for peer, a, payment, case, reason in peers if reason == ""]
            denominator = math.fsum(a for _, a, _, _ in valid)
            paid = math.fsum(p for _, _, p, _ in valid)
            close = math.fsum(c for _, _, _, c in valid)
            n = len({p for p, _, _, _ in valid})
            accepted = n >= 2 and denominator > 0 and paid >= 0
            ratio, development = ((paid / denominator, (paid + close) / denominator)
                                  if accepted else (None, None))
            if accepted:
                # Project the closing case directly rather than subtracting two
                # nearly equal floating-point amounts (CED minus payment ratio).
                selected[entity][lag] = (ratio, close / denominator)
            audit.append({"entity": entity, "from_lag": lag, "peer_groups": n,
                          "visible_peer_pairs": len(peers), "eligible_peer_pairs": len(valid),
                          "excluded_missing_bulk": sum(p[-1] == "missing bulk" for p in peers),
                          "excluded_nonpositive_opening_case": sum(p[-1] == "nonpositive opening case" for p in peers),
                          "excluded_negative_closing_case": sum(p[-1] == "negative closing case" for p in peers),
                          "signed_negative_paid_pairs_included": sum(p < 0 for _, _, p, _ in valid),
                          "opening_case_sum": denominator, "incremental_paid_sum": paid,
                          "closing_case_sum": close, "paid_to_case": ratio, "case_estimate_development": development,
                          "accepted": accepted, "reason": "" if accepted else
                          "negative aggregate paid increment" if paid < 0 else "insufficient eligible peer support"})
    return selected, audit


def project_case(case, factors, start_lag, endpoint):
    payments = []
    for age in range(start_lag, endpoint):
        payout, closing_factor = factors[age]
        payments.append(case * payout)
        case *= closing_factor
    return payments, case


def pce_predictions(training, withheld, endpoint):
    case_rows = list(case_audit(training))
    factors, factor_rows = pce_factors(training, endpoint)
    scores, exclusions, target_exclusions, forecasts = [], [], [], []
    for entity, grid in sorted(training.items()):
        for origin in sorted({year for year, _ in grid}):
            latest = max((c for (year, _), c in grid.items() if year == origin), key=lambda c: c.lag)
            if latest.lag >= endpoint:
                continue
            opening = case_proxy(latest)
            missing = [lag for lag in range(latest.lag, endpoint) if lag not in factors[entity]]
            reason = ("missing opening bulk" if opening is None else
                      "nonpositive opening case" if opening <= 0 else
                      "missing supported PCE factors" if missing else "")
            if reason:
                exclusions.append({"entity": entity, "origin": origin, "model": "paid_pce", "reason": reason})
                continue
            projection, close = project_case(opening, factors[entity], latest.lag, endpoint)
            forecasts.append({"entity": entity, "origin": origin, "lag_at_cutoff": latest.lag,
                              "opening_case_proxy": opening, "projected_case_proxy_at_endpoint": close,
                              "unpaid_to_endpoint": math.fsum(projection), "projected_next_year_paid": projection[0]})
            for target, predicted, target_lag in (
                (f"age{endpoint}_unpaid_proxy_paid", math.fsum(projection), endpoint),
                ("next_year_cash_paid", projection[0], latest.lag + 1),
            ):
                key = {"entity": entity, "origin": origin, "lag_at_cutoff": latest.lag,
                       "model": "paid_pce", "target": target}
                actual = withheld[entity].get((origin, target_lag))
                if actual is None:
                    target_exclusions.append({**key, "reason": "missing withheld target cell"})
                    continue
                observed = actual.paid - latest.paid
                scores.append({**key, "projected": predicted, "actual": observed,
                               "error": predicted - observed, "actual_calendar": actual.calendar})
    return scores, exclusions, target_exclusions, factor_rows, case_rows, forecasts
