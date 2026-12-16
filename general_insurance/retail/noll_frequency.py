"""Isolated reproduction of the Noll et al. French MTPL frequency baseline."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.special import xlogy
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import PoissonRegressor
from sklearn.preprocessing import OneHotEncoder
from threadpoolctl import threadpool_limits

from .data import FREQ, FREQ_COLUMNS, parse_arff, read_source


RECIPE = "noll-frequency-openml-v1-r35"
PAPER_SPLIT_COUNTS = [[579657, 28893, 1575, 74, 13], [64296, 3285, 209, 8, 3]]
PAPER_GOLDEN = {"constant": 33.861, "poisson_glm": 32.171}
PAPER_TOLERANCE = 0.0005


def r_mersenne_twister(seed):
    """Build NumPy's raw-word MT from the documented R seed expansion."""
    mask = 0xffffffff
    for _ in range(50):
        seed = (69069 * seed + 1) & mask
    state = np.empty(624, dtype=np.uint32)
    # R initializes 625 entries, then sets the first to the next-word index.
    seed = (69069 * seed + 1) & mask
    for i in range(len(state)):
        seed = (69069 * seed + 1) & mask
        state[i] = seed
    rng = np.random.RandomState()
    rng.set_state(("MT19937", state, 624, 0, 0))
    return rng


def paper_split(size, *, rejection=False):
    """R sample_without_replacement, with R 3.5 rounding, or modern comparator."""
    if size < 2:
        raise ValueError("Sample must have at least two rows")
    rng = r_mersenne_twister(100)
    pool = np.arange(size)
    train = np.empty(round(0.9 * size), dtype=pool.dtype)
    remaining = size
    if rejection:
        def draw_below(n, _):
            bits = (n - 1).bit_length()
            while True:
                candidate = 0
                for _ in range(0, bits + 1, 16):
                    candidate = (candidate << 16) | (int(rng.randint(2**32, dtype=np.uint32)) >> 16)
                candidate &= (1 << bits) - 1
                if candidate < n:
                    return candidate
    else:
        uniforms = rng.randint(2**32, size=len(train), dtype=np.uint32).astype(float) / 2**32

        def draw_below(n, i):
            return int(uniforms[i] * n)

    for i in range(len(train)):
        j = draw_below(remaining, i)
        train[i] = pool[j]
        remaining -= 1
        pool[j] = pool[remaining]
    # R negative indexing preserves source order for the complement.
    return train, np.sort(pool[:remaining])


def split_fingerprint(ids, ix):
    """Order-sensitive one-way SHA-256 of member IDs encoded as uint64 big-endian."""
    return hashlib.sha256(np.asarray(ids[ix], dtype=">u8").tobytes()).hexdigest()


def paper_preprocessing(frame):
    if not frame["IDpol"].is_unique or not frame["IDpol"].is_monotonic_increasing:
        raise ValueError("The paper split requires the original pinned input order")
    return frame.assign(
        ClaimNb=frame.ClaimNb.clip(upper=4),
        Exposure=frame.Exposure.clip(upper=1),
        area_order=frame.Area.map(dict(zip("ABCDEF", range(1, 7)))),
        power_band=frame.VehPower.clip(upper=9).astype(str),
        vehicle_age_band=np.searchsorted([0, 10], frame.VehAge, side="left").astype(str),
        driver_age_band=np.searchsorted([20, 25, 30, 40, 50, 70], frame.DrivAge, side="left").astype(str),
        bonus_cap=frame.BonusMalus.clip(upper=150),
        log_density=np.log(frame.Density),
    )


def paper_score(observed, predicted_counts):
    """100 times mean Poisson count unit deviance, denominator policy rows."""
    if len(observed) == 0 or not np.isfinite(predicted_counts).all() or (predicted_counts <= 0).any():
        raise ValueError("Count scores require a nonempty cohort and finite positive predictions")
    return float(200 * np.mean(xlogy(observed, observed / predicted_counts) - observed + predicted_counts))


def reproduce(frame):
    d = paper_preprocessing(frame)
    ids = d.IDpol.to_numpy(dtype=np.uint64)
    y = d.ClaimNb.to_numpy(dtype=np.int64)
    e = d.Exposure.to_numpy(dtype=float)
    train, test = paper_split(len(d))
    check_test = paper_split(len(d), rejection=True)[1]

    def census(ix):
        return {
            "policies": len(ix),
            "capped_recorded_claims": int(y[ix].sum()),
            "capped_claim_count_bins_0_to_4": np.bincount(y[ix], minlength=5).tolist(),
            "capped_exposure_years": float(e[ix].sum()),
            "claims_per_exposure_year": float(y[ix].sum()/e[ix].sum()),
            "ordered_policy_id_sha256": split_fingerprint(ids, ix),
        }

    cohorts = {"training": census(train), "holdout": census(test)}
    modern_holdout = census(check_test)
    paper_keys = ["training", "holdout"]
    matches_cohort = [cohorts[key]["capped_claim_count_bins_0_to_4"] for key in paper_keys] == PAPER_SPLIT_COUNTS
    if not matches_cohort or modern_holdout["ordered_policy_id_sha256"] == cohorts["holdout"]["ordered_policy_id_sha256"]:
        raise ValueError("Historical cohort or expected sampling negative control failed")

    categorical = ["power_band", "vehicle_age_band", "driver_age_band", "VehBrand", "VehGas", "Region"]
    numeric = ["area_order", "bonus_cap", "log_density"]
    encoder = ColumnTransformer([
        ("categorical", OneHotEncoder(drop="first", handle_unknown="error"), categorical),
        ("numeric", "passthrough", numeric),
    ])
    observed_train = y[train]
    exposure_train = e[train]
    with threadpool_limits(limits=1):
        x_train = encoder.fit_transform(d.iloc[train])
        x_test = encoder.transform(d.iloc[test])
        glm = PoissonRegressor(alpha=0.0, solver="newton-cholesky", max_iter=100, tol=1e-9)
        # At a log-link Poisson MLE, annualized count with exposure weight is
        # equivalent to aggregate count with log-exposure offset.
        glm.fit(x_train, observed_train / exposure_train, sample_weight=exposure_train)
        expected_train = glm.predict(x_train) * exposure_train
        expected_test = glm.predict(x_test) * e[test]

    mean = observed_train.sum() / exposure_train.sum()
    training_scores = {
        "constant": paper_score(observed_train, exposure_train * mean),
        "poisson_glm": paper_score(observed_train, expected_train),
    }
    test_scores = {
        "constant": paper_score(y[test], e[test] * mean),
        "poisson_glm": paper_score(y[test], expected_test),
    }
    checks = {
        "matches_published_cohort": matches_cohort,
        "modern_sampling_changes_cohort": True,
        "const_and_glm_match_published_rounding": all(
            abs(test_scores[k] - published) < PAPER_TOLERANCE for k, published in PAPER_GOLDEN.items()
        ),
    }
    return {
        "recipe": RECIPE,
        "source": {"openml_id": FREQ.dataset, "version": 1, "sha256": FREQ.sha256, "license": "CC0",
                   "download_url": FREQ.url},
        "split": {"seed": 100, "sampling": "R 3.5 rounding", "training_fraction": 0.9, **cohorts},
        "rounding_negative_control": {"sampling": "modern R rejection; not a model benchmark", **modern_holdout},
        "scores": {
            "metric": "100 * mean per-policy Poisson deviance of counts",
            "training": training_scores,
            "holdout": test_scores,
            "published_holdout": PAPER_GOLDEN,
            "published_boosting_holdout_reference_only": 31.468,
            "published_score_tolerance": PAPER_TOLERANCE,
        },
        "checks": checks,
        "limits": [
            "A paper reproduction, not the independent GI workflow evaluation.",
            "No time variable, temporal holdout, calibrated rates, or Kaggle evaluation.",
            "Original raw recorded claim counts and exposure are capped under this recipe only.",
            "The original boosted tree model was not run.",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True, help="Directory with pinned freMTPL2freq.arff")
    args = parser.parse_args(argv)
    try:
        if not (args.data_dir / FREQ.filename).is_file():
            raise ValueError(f"Place the original {FREQ.filename} in --data-dir; see {FREQ.url}")
        frame = parse_arff(read_source(args.data_dir, FREQ, download=False), FREQ_COLUMNS)
        result = reproduce(frame)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0 if all(result["checks"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
