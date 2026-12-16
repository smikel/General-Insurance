"""Aggregate validation evidence; no refitting, selection, or test access."""
import numpy as np
import pandas as pd

from .data import groups, numeric_field


def validation_halves(data, cfg):
    """Use the same diagnostic subsets for permutation and calibration."""
    if cfg.date:
        dates = pd.to_datetime(data[cfg.date].astype(str), format=cfg.date_format)
        distinct = pd.Index(dates.unique()).sort_values()
        if len(distinct) < 2:
            return (), "requires at least two distinct validation dates"
        first = (dates < distinct[len(distinct)//2]).to_numpy()
        method = "earlier and later validation dates"
    else:
        codes, keys = pd.factorize(groups(data, cfg.group))
        if len(keys) < 2:
            return (), "requires at least two validation groups"
        order = np.random.default_rng(cfg.seed + 11).permutation(len(keys))
        first = np.isin(codes, order[:(len(keys)+1)//2])
        method = "random validation halves by whole group, not temporal"
    return (np.flatnonzero(first), np.flatnonzero(~first)), method


def _supported(w, minimum):
    return len(w) >= 5 and w.sum() >= minimum


def _representative(raw, w):
    """Observed weighted median, never interpolation across a rating boundary."""
    order = np.argsort(raw, kind="stable")
    j = np.searchsorted(np.cumsum(w[order]), w.sum()/2)
    return float(raw[order[j]])


def _review_flag(first, second):
    if first is None or second is None:
        return "insufficient split support"
    if np.isclose(first, 1, rtol=1e-10) or np.isclose(second, 1, rtol=1e-10):
        return "crosses or touches 1"
    if min(first, second) > 1:
        return "both above 1"
    if max(first, second) < 1:
        return "both below 1"
    return "crosses or touches 1"


def driver_review(feature, features, models, selected, predict, training, validation):
    """Contrast actual mix calibration with a one-variable fixed-mix profile."""
    cfg = features.cfg
    if feature not in features.spec:
        raise ValueError("Choose a configured numeric or categorical driver")
    train, _, tw = training
    val, y, w, matrix = validation
    splits, method = validation_halves(val, cfg)
    labels, train_labels = features.labels(val, feature), features.labels(train, feature)
    raw = numeric_field(train, feature) if feature in cfg.numeric else None
    minimum = cfg.min_segment_weight
    suppressed = np.zeros(len(val), dtype=bool)
    levels = []
    for label in np.unique(labels):
        ft, fv = train_labels == label, labels == label
        if not _supported(tw[ft], minimum) or not _supported(w[fv], minimum):
            suppressed |= fv
            continue
        value = None
        if label != "(missing)":
            value = label.removeprefix("value: ") if raw is None else _representative(raw[ft], tw[ft])
        levels.append(dict(segment=str(label), profile_value=value, training_rows=int(ft.sum()),
                           training_weight=float(tw[ft].sum()), validation_rows=int(fv.sum()),
                           validation_weight=float(w[fv].sum())))
    levels.sort(key=lambda x: (x["profile_value"] is None, x["profile_value"]))
    report = {
        "feature": feature, "weight_basis": "claim count" if cfg.objective == "severity" else "exposure",
        "method": ("Validation only. Actual and fitted rates use each segment's own mix. "
                   "Fixed mix sets one feature to a training representative on the same weighted "
                   "validation profiles; combinations can be unrealistic. Association, not causation."),
        "split_method": method, "minimum_rows": 5, "minimum_weight": minimum,
        "suppressed_validation_rows": int(suppressed.sum()),
        "suppressed_validation_weight": float(w[suppressed].sum()),
        "selected_model": selected, "review_first": None,
        "reference_segment": None, "reference_profiles": 0, "profile_unavailable": {}, "rows": [],
    }
    if not levels:
        return report

    # Anchor to the largest supported non-missing segment, not the most favourable outcome.
    base = max((row for row in levels if row["profile_value"] is not None),
               key=lambda row: row["validation_weight"], default=None)
    if base is not None:
        report["reference_segment"] = base["segment"]
    n = min(len(val), 2048)
    idx = np.random.default_rng(cfg.seed + 29).choice(len(val), n, replace=False)
    reference = val.iloc[idx].copy()
    report["reference_profiles"] = n
    fitted = {key: predict(model, matrix) for key, model in models.items()}
    standardised = {key: {} for key in models}
    for row in levels:
        label = row["segment"]
        mask = labels == label
        actual = float(np.dot(w[mask], y[mask]))
        reference[feature] = row["profile_value"] if row["profile_value"] is not None else np.nan
        varied = features.transform(reference)
        for key, model in models.items():
            expected = float(np.dot(w[mask], fitted[key][mask]))
            ae = [None, None]
            for i, half in enumerate(splits):
                loc = half[mask[half]]
                if _supported(w[loc], minimum):
                    ae[i] = float(np.dot(w[loc], y[loc])/np.dot(w[loc], fitted[key][loc]))
            report["rows"].append({
                **row, "model": key, "observed_rate": actual / row["validation_weight"],
                "fitted_rate": expected / row["validation_weight"],
                "observed_total": actual, "expected_total": expected,
                "observed_minus_expected": actual - expected, "actual_expected": actual / expected,
                "half_1_ae": ae[0], "half_2_ae": ae[1], "ae_pattern": _review_flag(*ae),
            })
            if key not in report["profile_unavailable"]:
                try:
                    standardised[key][label] = float(np.average(predict(model, varied), weights=w[idx]))
                except (ValueError, TypeError, OverflowError):
                    # An adapter can reject a synthetic combination but still score real rows.
                    report["profile_unavailable"][key] = "Rejected fixed-mix prediction; actual-mix scores retained"
                    standardised[key].clear()
    for row in report["rows"]:
        rates = standardised[row["model"]]
        row["fixed_mix_rate"] = rates.get(row["segment"])
        row["fixed_mix_relativity"] = (rates[row["segment"]] / rates[base["segment"]]
                                       if rates and base is not None else None)
    consistent = (row for row in report["rows"]
                  if row["model"] == selected and row["ae_pattern"] in ("both above 1", "both below 1"))
    priority = max(consistent, key=lambda row: abs(row["observed_minus_expected"]), default=None)
    if priority is not None:
        report["review_first"] = {k: priority[k] for k in
                                  ("segment", "observed_total", "expected_total", "half_1_ae", "half_2_ae")}
    return report


def plot_driver_review(report):
    """Two comparable scales and a common support axis. Matplotlib is notebook-only."""
    import matplotlib.pyplot as plt

    data = pd.DataFrame(report["rows"])
    if data.empty:
        raise ValueError("No supported segments to plot")
    levels = data.drop_duplicates("segment")
    models = data.model.unique()
    y = np.arange(len(levels))
    labels = [f"{r.segment}   ·   {r.validation_weight:,.1f}" for r in levels.itertuples()]
    height = max(4.5, 2 + max(.65, .14*len(models))*len(levels))
    fig, (rates, factors) = plt.subplots(1, 2, sharey=True, layout="constrained", figsize=(11, height))
    fig.suptitle(f"{report['feature']}  /  Validation  ·  labels show {report['weight_basis']}")
    span = .38 if len(models) > 4 else .25
    offsets = np.linspace(-span, span, len(models)+1)
    rates.scatter(levels.observed_rate, y+offsets[0], color="#202020", marker="D", label="Observed")
    factors.axvline(1, color="#606060", linestyle="--", linewidth=1)
    colors = ("#8E44AD", "#2364AA", "#BB4D00", "#007B6F", "#B5235E", "#006F98", "#80710C")
    for i, model in enumerate(models):
        points = data.loc[data.model == model]
        style = dict(color=colors[i % len(colors)], marker="os^vPXh"[i % 7], label=model)
        rates.scatter(points.fitted_rate, y+offsets[i+1], **style)
        if points.fixed_mix_relativity.notna().any():
            factors.scatter(points.fixed_mix_relativity, y+offsets[i+1], **style)
    rates.set(yticks=y, yticklabels=labels, title="Observed mix", xlabel="Weighted outcome rate")
    rates.set_ylim(len(levels)-.5, -.5)
    factors.set(title="Fixed mix", xlabel=f"Relativity vs {report['reference_segment'] or 'no reference'}")
    for ax in (rates, factors):
        for i in y[::2]:
            ax.axhspan(i-.5, i+.5, facecolor="#F0F3F7", zorder=0)
        ax.grid(axis="x", alpha=.22)
        ax.set_axisbelow(True)
        ax.spines[["right", "top"]].set_visible(False)
    rates.legend(loc="upper center", bbox_to_anchor=(.5, -.15), ncol=min(4, len(models)+1), frameon=False)
    return fig
