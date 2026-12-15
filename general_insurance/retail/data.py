"""Pinned French motor source and auditable reconciliation."""
from dataclasses import dataclass
import hashlib
import io
from pathlib import Path
import re
import tempfile
import urllib.request

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Source:
    dataset: int
    filename: str
    url: str
    sha256: str
    size: int


FREQ = Source(41214, "freMTPL2freq.arff",
    "https://openml.org/data/v1/download/20649148/freMTPL2freq.arff",
    "a45363e056e2ea56408b38eeb9d4d04d7f6c6982eb7a14ed5e807c7c71807cdd", 36288567)
SEV = Source(41215, "freMTPL2sev.arff",
    "https://openml.org/data/v1/download/20649149/freMTPL2sev.arff",
    "047632016b87e132247124f449a95d6d0e9f8ba05f2fe0947ef76ab8aaa10e0a", 376555)
CATEGORICAL = ("Area", "VehBrand", "VehGas", "Region")
NUMERIC = ("VehPower", "VehAge", "DrivAge", "BonusMalus", "Density")
FREQ_COLUMNS = ("IDpol", "ClaimNb", "Exposure", "Area", "VehPower", "VehAge",
                "DrivAge", "BonusMalus", "VehBrand", "VehGas", "Density", "Region")
SEV_COLUMNS = ("IDpol", "ClaimAmount")


def verify(payload, source):
    if len(payload) != source.size or hashlib.sha256(payload).hexdigest() != source.sha256:
        raise ValueError(f"Checksum/size mismatch for OpenML {source.dataset}; file was not accepted")
    return payload


def read_source(root: Path, source: Source, download: bool):
    path = root / source.filename
    if path.is_file():
        if path.stat().st_size != source.size:
            raise ValueError(f"Size mismatch for OpenML {source.dataset}; file was not accepted")
        return verify(path.read_bytes(), source)
    if not download:
        raise ValueError(f"OpenML {source.dataset} missing: place {source.filename} in --data-dir or enable --download")
    with urllib.request.urlopen(source.url, timeout=75) as response:
        if not response.url.startswith("https://"):
            raise ValueError("Source redirected away from HTTPS")
        payload = verify(response.read(source.size + 1), source)
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
        tmp.write(payload)
        staged = Path(tmp.name)
    try:
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
    return payload


def parse_arff(payload: bytes, expected):
    chunks = re.split(r"^@data[ \t]*\r?\n", payload.decode("utf-8"), maxsplit=1, flags=re.I | re.M)
    if len(chunks) != 2:
        raise ValueError("ARFF data marker missing")
    header, data = chunks
    names = tuple(n.strip("'\"") for n in re.findall(r"^@attribute\s+(\S+)", header, re.I | re.M))
    if names != expected:
        raise ValueError("Source schema changed")
    frame = pd.read_csv(io.StringIO(data), header=None, names=names, quotechar="'", comment="%",
                        skipinitialspace=True, na_values="?")
    if not isinstance(frame.index, pd.RangeIndex) or frame.isna().any().any():
        raise ValueError("Malformed source data or missing field")
    return frame


def strict_int(series, label, min_value):
    array = pd.to_numeric(series, errors="raise").to_numpy(dtype=float)
    if not np.isfinite(array).all() or ((array % 1) != 0).any() or (array < min_value).any() or (array >= 2**53).any():
        raise ValueError(f"Invalid {label}: expected finite integers greater than or equal to {min_value}")
    return array.astype("int64")


def reconcile(freq, sev):
    freq, sev = freq.copy(), sev.copy()
    freq["IDpol"] = strict_int(freq["IDpol"], "frequency policy key", 1)
    sev["IDpol"] = strict_int(sev["IDpol"], "severity policy key", 1)
    freq["ClaimNb"] = strict_int(freq["ClaimNb"], "recorded count", 0)
    if not freq["IDpol"].is_unique:
        raise ValueError("Duplicate frequency policy IDs; exposure cannot be allocated safely")
    for c in ("Exposure", *NUMERIC):
        freq[c] = pd.to_numeric(freq[c], errors="raise")
        if not np.isfinite(freq[c]).all() or (freq[c] < 0).any():
            raise ValueError(f"Invalid {c}: nonnegative finite values required")
    if (freq["Exposure"] <= 0).any():
        raise ValueError("Nonpositive earned exposure")
    if freq[list(CATEGORICAL)].isna().any().any():
        raise ValueError("Missing categorical proxy on pinned source")
    sev["ClaimAmount"] = pd.to_numeric(sev["ClaimAmount"], errors="raise")
    if not np.isfinite(sev["ClaimAmount"]).all() or (sev["ClaimAmount"] <= 0).any():
        raise ValueError("Nonpositive/missing severity requires a different loss basis")
    claims = sev.groupby("IDpol", sort=True)["ClaimAmount"].agg(severity_rows="count", amount="sum")
    orphans = claims[~claims.index.isin(freq["IDpol"])]
    joined = freq.join(claims, on="IDpol", validate="one_to_one").sort_values("IDpol", ignore_index=True)
    linked = joined["severity_rows"].notna()
    pos = joined["ClaimNb"] > 0
    same_count = joined["ClaimNb"].eq(joined["severity_rows"])
    statuses = (
        ["reconciled_positive", "reconciled_zero", "positive_no_amount",
         "count_mismatch", "zero_with_amount"]
    )
    joined["match_status"] = np.select(
        [linked & pos & same_count, ~linked & ~pos, ~linked & pos, linked & pos & ~same_count, linked & ~pos],
        statuses, default="invalid")
    joined["loss_eligible"] = joined["match_status"].isin(statuses[:2])
    joined.loc[joined["match_status"].eq("reconciled_zero"), "amount"] = 0.0
    if (joined["match_status"] == "invalid").any() or not np.isclose(
            joined["amount"].sum() + orphans["amount"].sum(), sev["ClaimAmount"].sum(), rtol=1e-12, atol=1e-6):
        raise ValueError("Severity source total does not reconcile")
    rows = []
    for status in statuses:
        subset = joined.loc[joined["match_status"].eq(status)]
        rows.append(dict(status=status, policy_keys=len(subset), exposure=subset["Exposure"].sum(),
                         recorded_count=int(subset["ClaimNb"].sum()),
                         severity_rows=int(subset["severity_rows"].sum()), amount=subset["amount"].sum(min_count=1)))
    rows.append(dict(status="orphan_severity", policy_keys=len(orphans), exposure=None, recorded_count=None,
                     severity_rows=int(orphans["severity_rows"].sum()), amount=orphans["amount"].sum()))
    rows.append(dict(status="frequency_input", policy_keys=len(freq), exposure=freq["Exposure"].sum(),
                     recorded_count=int(freq["ClaimNb"].sum()), severity_rows=None, amount=None))
    rows.append(dict(status="severity_input", policy_keys=len(claims), exposure=None, recorded_count=None,
                     severity_rows=len(sev), amount=sev["ClaimAmount"].sum()))
    rows.append(dict(status="exposure_above_one_retained", policy_keys=int((freq["Exposure"] > 1).sum()),
                     exposure=freq.loc[freq["Exposure"] > 1, "Exposure"].sum(),
                     recorded_count=None, severity_rows=None, amount=None))
    return joined, rows


def coverage(joined):
    result = []
    for field in ("Region", "Area", "VehAge"):
        values = joined[field]
        if field == "VehAge":
            values = pd.cut(values, [-1, 3, 8, 15, np.inf], labels=["0-3", "4-8", "9-15", "16+"], right=True)
        for value, group in joined.groupby(values, observed=True):
            paired = group.loc[group["loss_eligible"]]
            result.append(dict(dimension=field, level=value, policies=len(group), exposure=group["Exposure"].sum(),
                               reported_claims=int(group["ClaimNb"].sum()), paired_policies=len(paired),
                               paired_exposure=paired["Exposure"].sum(), paired_claims=int(paired["ClaimNb"].sum()),
                               positive_policies=int(group["ClaimNb"].gt(0).sum()),
                               paired_positive_policies=int(paired["ClaimNb"].gt(0).sum())))
    return result


def bucket(policy_id, seed):
    raw = f"{seed}:{int(policy_id)}".encode("ascii")
    return int.from_bytes(hashlib.blake2b(raw, digest_size=8).digest(), "big") % 100


def partitions(frame, seed):
    buckets = frame["IDpol"].map(lambda key: bucket(key, seed))
    return [frame.loc[select].copy() for select in (buckets.lt(60), buckets.between(60, 79), buckets.ge(80))]
