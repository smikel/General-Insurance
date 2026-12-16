"""Input contracts and target-blind partitioning."""
from dataclasses import dataclass, field
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

from general_insurance.retail.data import FREQ, FREQ_COLUMNS, parse_arff, verify


@dataclass(frozen=True)
class Config:
    path: str
    objective: str
    count: str | None = None
    loss: str | None = None
    exposure: str | None = None
    group: str | None = None
    date: str | None = None
    date_format: str = "%Y-%m-%d"
    validation_start: str | None = None
    test_start: str | None = None
    seed: int = 20261215
    numeric: tuple[str, ...] = ()
    categorical: tuple[str, ...] = ()
    bands: dict = field(default_factory=dict)
    splines: dict = field(default_factory=dict)
    models: dict = field(default_factory=lambda: {"constant": {}, "glm": {}})
    selection_model: str | None = None
    selection_reason: str | None = None
    min_segment_weight: float = 30.0
    max_category_levels: int = 64
    tweedie_power: float = 1.5
    segments: tuple[str, ...] = ()
    available_at_quote: bool = False
    unit_exposure: bool = False
    severity_basis: str = "policy_aggregate"

    def __post_init__(self):
        if self.objective not in {"frequency", "severity", "pure_premium"}:
            raise ValueError("objective must be frequency, severity or pure_premium")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool) or not 0 <= self.seed < 2**31:
            raise ValueError("seed must be an integer in [0, 2**31)")
        if not self.available_at_quote:
            raise ValueError("Review selected features for quote-time availability and set available_at_quote=True")
        columns = [x for x in (self.count, self.loss, self.exposure, self.group, self.date) if x]
        if len(set(columns)) != len(columns):
            raise ValueError("Count, loss, exposure, group and date roles must name different columns")
        features = [*self.numeric, *self.categorical]
        if not features or len(set(features)) != len(features) or (set(columns) & set(features)):
            raise ValueError("Declare unique numeric/categorical quote-time features, excluding targets, exposure, IDs and dates")
        if (set(self.bands) | set(self.splines)) - set(self.numeric) or set(self.bands) & set(self.splines):
            raise ValueError("A numeric feature can be raw, banded or spline, not both banded and spline")
        if set(self.segments) - set(features):
            raise ValueError("Segments must be named configured features")
        if self.date and not (self.validation_start and self.test_start):
            raise ValueError("Dated data needs validation_start and test_start calendar cutoffs")
        if not self.date and (self.validation_start or self.test_start):
            raise ValueError("Calendar cutoffs require a date column")
        if not self.date and not self.group:
            raise ValueError("Undated data needs a stable policy/row key for group-hash splitting")
        if self.objective == "frequency" and not self.count:
            raise ValueError("Frequency requires a count column")
        if self.objective != "frequency" and not self.loss:
            raise ValueError("Severity and pure premium require an explicitly defined loss column")
        if self.objective != "severity" and bool(self.exposure) == self.unit_exposure:
            raise ValueError("For frequency/pure premium specify an exposure column or explicitly declare unit_exposure=True")
        if self.severity_basis not in {"policy_aggregate", "claim_row"}:
            raise ValueError("severity_basis must be policy_aggregate or claim_row")
        if self.objective == "severity" and ((self.severity_basis == "policy_aggregate") != bool(self.count)):
            raise ValueError("Policy-aggregate severity needs claim count; claim-row severity requires count=None")
        if bool(self.selection_model) != bool(self.selection_reason) or (
            self.selection_model and self.selection_model not in self.models
        ):
            raise ValueError("A reviewed model selection needs a configured selection_model and selection_reason")
        if not self.models or not 1 < self.tweedie_power < 2:
            raise ValueError("Select candidate models and a common Tweedie power in (1, 2)")
        if not np.isfinite(self.min_segment_weight) or self.min_segment_weight < 0 or self.max_category_levels < 2:
            raise ValueError("Use a nonnegative segment minimum and at least two category levels")


def load(cfg):
    path = Path(cfg.path).expanduser()
    payload = path.read_bytes()
    fingerprint = hashlib.sha256(payload).hexdigest()
    if path.suffix.lower() == ".csv":
        import io
        frame = pd.read_csv(io.BytesIO(payload), dtype={cfg.group: "string"} if cfg.group else None)
    elif path.suffix.lower() == ".parquet":
        import io
        frame = pd.read_parquet(io.BytesIO(payload))
    elif path.suffix.lower() == ".arff":
        frame = parse_arff(verify(payload, FREQ), FREQ_COLUMNS)
    else:
        raise ValueError("Use CSV, Parquet (requires pyarrow), or the pinned French motor frequency ARFF")
    columns = [*cfg.numeric, *cfg.categorical, cfg.count, cfg.loss, cfg.exposure, cfg.group, cfg.date]
    if missing := sorted(set(c for c in columns if c) - set(frame)):
        raise ValueError(f"Required columns missing: {missing}")
    return frame, fingerprint


def numeric_field(data, name):
    translated = pd.to_numeric(data[name], errors="coerce")
    out = translated.to_numpy(dtype=float, na_value=np.nan)
    return out


def groups(frame, col):
    values = frame[col]
    if values.isna().any() or values.astype(str).str.strip().eq("").any():
        raise ValueError("Split group IDs must be populated")
    if pd.api.types.is_numeric_dtype(values) and (values % 1 == 0).all():
        values = values.astype("int64")
    return values.astype(str).to_numpy()


def partitions(data, cfg):
    n = len(data)
    keys = groups(data, cfg.group) if cfg.group else None
    purged = 0
    if cfg.date:
        dates = pd.to_datetime(data[cfg.date].astype(str), format=cfg.date_format, errors="coerce")
        a, b = (pd.to_datetime(s, format=cfg.date_format) for s in (cfg.validation_start, cfg.test_start))
        if dates.isna().any() or a >= b:
            raise ValueError("Use valid dates, with validation_start earlier than test_start")
        codes = np.select([dates < a, dates < b], [0, 1], default=2)
        if keys is not None:
            latest = pd.Series(codes).groupby(keys, sort=False).transform("max").to_numpy()
            purge = latest > codes
            purged = int(purge.sum())
            codes[purge] = -1
        method = "calendar cutoffs; drop earlier rows of groups crossing cutoffs" if keys is not None else "calendar cutoffs; no group supplied"
    else:
        unique = pd.unique(keys)
        to_bucket = {key: int.from_bytes(hashlib.blake2b(f"{cfg.seed}:{key}".encode("utf-8"), digest_size=8).digest(), "big") % 100 for key in unique}
        codes = np.array([0 if to_bucket[k] < 60 else 1 if to_bucket[k] < 80 else 2 for k in keys], dtype=np.int8)
        method = "deterministic group hash 60/20/20; not temporal"
    parts = [np.flatnonzero(codes == code) for code in range(3)]
    if not all(len(p) for p in parts):
        raise ValueError(f"Empty split after grouping/purging; census {[len(p) for p in parts]}, purged {purged}")
    h = hashlib.sha256()
    for part in parts:
        h.update(len(part).to_bytes(8, "big"))
        h.update(part.astype(">u8").tobytes())
    return parts, {"method": method, "training_rows": len(parts[0]), "validation_rows": len(parts[1]),
                   "test_rows": len(parts[2]), "earlier_group_rows_purged": purged, "input_rows": n,
                   "partition_sha256": h.hexdigest(), "group_supplied": bool(cfg.group)}


def target(data, cfg):
    """Construct observed annual rate (or positive average severity) and weight."""
    count = numeric_field(data, cfg.count) if cfg.count else None
    if count is not None and (not np.isfinite(count).all() or (count < 0).any() or (count % 1 != 0).any()):
        raise ValueError("Counts must be finite nonnegative integers; review invalid rows upstream")
    if cfg.objective == "frequency":
        numerator = count
    else:
        numerator = numeric_field(data, cfg.loss)
        if not np.isfinite(numerator).all() or (numerator < 0).any():
            raise ValueError("Losses must be finite and nonnegative for these objectives; review recoveries and missing amounts upstream")
        if count is not None and ((count == 0) & (numerator != 0)).any():
            raise ValueError("Nonzero losses with no claims: document and reconcile before fitting")
    eligible = np.ones(len(data), dtype=bool)
    if cfg.objective == "severity":
        weight = count if count is not None else np.ones(len(data))
        eligible = weight > 0
        if (numerator[eligible] <= 0).any():
            raise ValueError("Gamma severity needs positive dollars for eligible claims; reconcile zero-paid positives first")
    else:
        weight = numeric_field(data, cfg.exposure) if cfg.exposure else np.ones(len(data))
        if not np.isfinite(weight).all() or (weight <= 0).any():
            raise ValueError("Exposure must be finite and positive; review eligibility upstream")
    y = np.divide(numerator, weight, where=eligible, out=np.zeros(len(data)))
    if not (np.isfinite(y).all() and np.isfinite(weight.sum()) and np.isfinite(numerator.sum())):
        raise ValueError("Target construction overflows; review source scale")
    return y, weight, eligible
