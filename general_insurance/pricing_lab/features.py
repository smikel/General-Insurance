"""Train-only feature building and aggregated feature profiles."""
import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.preprocessing import OneHotEncoder, SplineTransformer

from .data import numeric_field


def weighted_quantile(values, weight, quantiles):
    mask = np.isfinite(values) & (weight > 0)
    if not mask.any():
        raise ValueError("No eligible finite values in training")
    vals, w = values[mask], weight[mask]
    order = np.argsort(vals, kind="stable")
    return np.interp(quantiles, (np.cumsum(w[order]) - .5 * w[order]) / w.sum(), vals[order])


def categorical_values(frame, name):
    s = frame[name].astype("string").str.strip()
    return ("value: " + s).mask(s.eq(""), None).fillna("(missing)").to_numpy(dtype=str)


def binned(values, edges):
    bounds = np.array([-np.inf, *edges, np.inf])
    out = np.searchsorted(bounds, values, side="right") - 1
    labels = np.array([f"[{l:g}, {r:g})" for l, r in zip(bounds[:-1], bounds[1:])])
    return np.where(np.isfinite(values), labels[np.clip(out, 0, len(labels)-1)], "(missing)")


class Features:
    def __init__(self, cfg):
        self.cfg = cfg

    def fit(self, train, weight):
        self.spec, self.profiles = {}, []
        for name in self.cfg.numeric:
            raw = numeric_field(train, name)
            finite = np.isfinite(raw)
            if np.any(~finite & train[name].notna().to_numpy()):
                raise ValueError(f"Invalid nonnumeric or infinite values in numeric feature: {name}")
            qs = weighted_quantile(raw, weight, [0, .1, .25, .5, .75, .9, 1])
            median = float(qs[3])
            imputed = np.where(finite, raw, median)
            if name in self.cfg.bands:
                edges = np.array(self.cfg.bands[name], dtype=float)
                if edges.ndim != 1 or not len(edges) or not np.isfinite(edges).all() or np.any(np.diff(edges) <= 0):
                    raise ValueError(f"Band edges must be finite and strictly increasing for {name}")
                labels = binned(raw, edges)
                categories = np.unique(binned(np.r_[edges[0]-1, edges, np.nan], edges))
                enc = OneHotEncoder(categories=[categories], sparse_output=True, handle_unknown="error")
                enc.fit(labels[:, None])
                spec = {"kind": "band", "encoder": enc, "edges": edges.tolist(), "audit_edges": edges.tolist()}
            elif name in self.cfg.splines:
                n = self.cfg.splines[name]
                if not isinstance(n, int) or isinstance(n, bool) or not 2 <= n <= 12:
                    raise ValueError(f"Set spline knots in 2–12 for {name}")
                knot = weighted_quantile(raw, weight, np.linspace(0, 1, n))
                if np.any(np.diff(knot) <= 0):
                    raise ValueError(f"Spline for {name} has repeated weighted knots; use fewer knots or fixed bands")
                spline = SplineTransformer(knots=knot[:, None], include_bias=False,
                                           extrapolation="constant", sparse_output=True)
                spline.fit(imputed[:, None])
                spec = {"kind": "spline", "transformer": spline, "median": median,
                        "knots": knot.tolist(), "audit_edges": np.unique(qs[1:-1]).tolist()}
            else:
                center = float(np.average(imputed, weights=weight))
                std = float(np.sqrt(np.average((imputed-center)**2, weights=weight))) or 1.
                spec = {"kind": "numeric", "median": median, "center": center,
                        "std": std, "audit_edges": np.unique(qs[1:-1]).tolist()}
            self.spec[name] = spec
            self.profiles.append({"feature": name, "transform": spec["kind"], "row_count": len(train),
                                  "missing_rows": int((~finite).sum()), "missing_weight": float(weight[~finite].sum()),
                                  **dict(zip(("min", "p10", "p25", "median", "p75", "p90", "max"), map(float, qs)))})
        for name in self.cfg.categorical:
            raw = categorical_values(train, name)
            labels = np.unique(raw)
            if len(labels) > self.cfg.max_category_levels:
                raise ValueError(f"Too many training levels for {name}; group sparse levels or remove identifier-like features")
            categories = np.unique(np.r_[list(labels), ["(missing)", "(unseen)"]])
            enc = OneHotEncoder(categories=[categories], sparse_output=True, handle_unknown="error").fit(raw[:, None])
            self.spec[name] = {"kind": "category", "encoder": enc, "known": set(labels), "training_levels": len(labels)}
            self.profiles.append({"feature": name, "transform": "category", "row_count": len(train),
                                  "training_levels": len(labels), "missing_rows": int(np.sum(raw == "(missing)")),
                                  "missing_weight": float(weight[raw == "(missing)"].sum())})
        return self

    def labels(self, frame, name):
        spec = self.spec[name]
        if spec["kind"] == "category":
            vals = categorical_values(frame, name)
            return np.where(np.isin(vals, list(spec["known"] | {"(missing)"})), vals, "(unseen)")
        vals = numeric_field(frame, name)
        if np.any(~np.isfinite(vals) & frame[name].notna().to_numpy()):
            raise ValueError(f"Invalid nonnumeric or infinite values in numeric feature: {name}")
        return binned(vals, spec["audit_edges"])

    def transform(self, frame):
        blocks = []
        slices = {}
        n = 0
        for name, s in self.spec.items():
            if s["kind"] in {"category", "band"}:
                block = s["encoder"].transform(self.labels(frame, name)[:, None])
            else:
                raw = numeric_field(frame, name)
                bad = ~np.isfinite(raw)
                if (bad & frame[name].notna().to_numpy()).any():
                    raise ValueError(f"Invalid nonnumeric or infinite values in numeric feature: {name}")
                x = np.where(bad, s["median"], raw)
                if s["kind"] == "spline":
                    block = sparse.hstack([s["transformer"].transform(x[:, None]), bad[:, None]], format="csr")
                else:
                    block = sparse.csr_matrix(np.column_stack(((x-s["center"])/s["std"], bad)))
            slices[name] = slice(n, n+block.shape[1])
            n += block.shape[1]
            blocks.append(block)
        self.slices = slices
        return sparse.hstack(blocks, format="csr")

    def manifest(self):
        return {name: {k: v for k, v in s.items() if k not in {"encoder", "transformer", "known"}}
                for name, s in self.spec.items()}
