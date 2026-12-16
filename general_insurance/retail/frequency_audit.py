"""Within-cohort frequency ablations and severity-link selection diagnostics."""
import numpy as np
import pandas as pd
from sklearn.linear_model import PoissonRegressor

from .model import FAMILIES, SPLIT_NAMES, bootstrap_delta, fit_glm, per_row_deviance


AGE_LABELS = ("under 25", "25-34", "35-49", "50-64", "65+")
BONUS_LABELS = ("50 or less", "51-75", "76-99", "100", "over 100")
BOOTSTRAP_REPEATS = 160


def tally(frame):
    return (len(frame), float(frame["Exposure"].sum()), int(frame["ClaimNb"].gt(0).sum()),
            int(frame["ClaimNb"].sum()))


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def selection_rows(split_frames):
    """Compare retained shares and cohort composition without exposing policy keys."""
    output = []
    for name, frame in zip(SPLIT_NAMES, split_frames):
        age = pd.cut(frame["DrivAge"], [-np.inf, 25, 35, 50, 65, np.inf],
                     labels=AGE_LABELS, right=False)
        bonus = pd.cut(frame["BonusMalus"], [-np.inf, 50, 75, 99, 100, np.inf],
                       labels=BONUS_LABELS)
        if age.isna().any() or bonus.isna().any():
            raise ValueError("Missing driver-age or bonus-malus diagnostic band")
        whole = tally(frame)
        retained = tally(frame.loc[frame["loss_eligible"]])

        def row(dimension, group, age_band="", bonus_band=""):
            broad = tally(group)
            paired = tally(group.loc[group["loss_eligible"]])
            item = dict(split=name, dimension=dimension, age_band=age_band, bonus_malus_band=bonus_band)
            for label, totals in (("broad", broad), ("paired", paired),
                                  ("excluded", tuple(a - b for a, b in zip(broad, paired)))):
                item.update((f"{label}_{key}", value) for key, value in
                            zip(("policies", "exposure", "positive_policies", "reported_claims"), totals))
            item.update(broad_exposure_share=ratio(broad[1], whole[1]),
                        paired_exposure_share=ratio(paired[1], retained[1]),
                        broad_positive_share=ratio(broad[2], whole[2]),
                        paired_positive_share=ratio(paired[2], retained[2]),
                        exposure_retained=ratio(paired[1], broad[1]),
                        positive_policies_retained=ratio(paired[2], broad[2]))
            return item

        output.append(row("portfolio", frame))
        output.extend(row("driver_age", group, age_band=level)
                      for level, group in frame.groupby(age, observed=True))
        output.extend(row("bonus_malus", group, bonus_band=level)
                      for level, group in frame.groupby(bonus, observed=True))
        output.extend(row("driver_age_by_bonus_malus", group, age_band=ages, bonus_band=bonuses)
                      for (ages, bonuses), group in frame.groupby([age, bonus], observed=True))
    return output


def deltas(train, final, seed):
    y = train["ClaimNb"] / train["Exposure"]
    weights = final["Exposure"].to_numpy()
    observed = final["ClaimNb"].to_numpy() / weights
    full = fit_glm(train, y, train["Exposure"], PoissonRegressor)
    full_loss = per_row_deviance(observed, full(final), 1)
    for family, (columns, _) in FAMILIES.items():
        drop = fit_glm(train, y, train["Exposure"], PoissonRegressor, exclusions=columns)
        drop_loss = per_row_deviance(observed, drop(final), 1)
        # Same policies/exposures in each comparison and same resamples across families.
        gain = drop_loss - full_loss
        lo, hi = bootstrap_delta(gain, weights, seed, repeats=BOOTSTRAP_REPEATS)
        yield family, columns, full_loss, drop_loss, lo, hi


def score_slice(full_loss, drop_loss, exposure):
    full_score = float(np.average(full_loss, weights=exposure))
    drop_score = float(np.average(drop_loss, weights=exposure))
    gain = float(np.average(drop_loss - full_loss, weights=exposure))
    # Express the gain relative to the specific dropped-family comparator.
    return dict(full_deviance=full_score, drop_family_deviance=drop_score,
                incremental_deviance=gain, relative_gain=ratio(gain, drop_score) if drop_score > 0 else None)


def audit_frequency(split_frames, seed):
    """Cohorts overlap; claims, gains and intervals are not independent between cohorts."""
    train, _, final = split_frames
    drivers, regions = [], []
    for i, (cohort, a, b) in enumerate((
        ("broad_reported_count", train, final),
        ("severity_matched_count", train.loc[train["loss_eligible"]], final.loc[final["loss_eligible"]]),
    )):
        if a.empty or b.empty or not a["ClaimNb"].gt(0).any() or not b["ClaimNb"].gt(0).any():
            raise ValueError("Each audited cohort needs exposure and positive train/final counts")
        policies, exposure, positive, reports = tally(b)
        wi = b["Exposure"].to_numpy()
        for family, columns, full, drop, lo, hi in deltas(a, b, seed + 601 + i):
            drivers.append(dict(
                cohort=cohort, family=family, dropped_columns="; ".join(columns),
                train_policies=len(a), final_policies=policies, final_exposure=exposure,
                final_positive_policies=positive, final_reported_claims=reports,
                **score_slice(full, drop, wi), bootstrap_lo=lo, bootstrap_hi=hi,
                conditional_direction="helps" if lo > 0 else "hurts" if hi < 0 else "unclear",
            ))
            for region in sorted(b["Region"].unique()):
                mask = b["Region"].eq(region).to_numpy()
                count, region_exposure, pos, claims = tally(b.loc[mask])
                regions.append(dict(
                    cohort=cohort, family=family, dimension="final_policy_region_slice", level=region,
                    final_policies=count, final_exposure=region_exposure,
                    final_positive_policies=pos, final_reported_claims=claims,
                    **score_slice(full[mask], drop[mask], wi[mask]),
                ))
    return drivers, regions, selection_rows(split_frames)
