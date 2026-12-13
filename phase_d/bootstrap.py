"""Paired block bootstrap (Phase D-A, Requirements 8.6, 8.10, 8.11, 11.1).

For ONE Horizon. Per location, origins are grouped by UTC calendar day, the days
(counted from the location's first origin day) are cut into consecutive
non-overlapping blocks of ``block_days`` days (the last block may be shorter),
and each block keeps (n_origins, sum candidate abs error, sum persistence abs
error). A candidate error and the persistence error of one origin are never
separated. Blocks are resampled with replacement within a location only.

Standard library and NumPy only. No clock, environment or network.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

__all__ = ["LocationErrors", "IntervalEstimate", "BootstrapResult", "paired_block_bootstrap"]

_HOURS_PER_DAY = 24


@dataclass(frozen=True)
class LocationErrors:
    location_id: str
    origins: np.ndarray  # datetime64[h], UTC
    candidate_abs_errors: np.ndarray
    persistence_abs_errors: np.ndarray


@dataclass(frozen=True)
class IntervalEstimate:
    point: float
    ci_low: float
    ci_high: float


@dataclass(frozen=True)
class BootstrapResult:
    pooled: IntervalEstimate
    per_location: dict  # location_id -> IntervalEstimate
    resamples: int
    seed: int
    block_days: int
    numpy_version: str
    pooled_samples: Optional[np.ndarray] = None


def _reduction(cand, pers):
    """1 - cand/pers, vectorised; pers == 0 gives 0.0 (cand == 0) or -inf."""
    cand = np.asarray(cand, dtype=np.float64)
    pers = np.asarray(pers, dtype=np.float64)
    out = np.empty(np.broadcast(cand, pers).shape, dtype=np.float64)
    zero = pers == 0.0
    safe = np.where(zero, 1.0, pers)
    out[...] = 1.0 - cand / safe
    out = np.where(zero, np.where(cand == 0.0, 0.0, -np.inf), out)
    return out if out.ndim else float(out)


def _blocks(loc: LocationErrors, block_days: int):
    origins = np.asarray(loc.origins)
    cand = np.asarray(loc.candidate_abs_errors, dtype=np.float64).ravel()
    pers = np.asarray(loc.persistence_abs_errors, dtype=np.float64).ravel()
    if origins.ndim != 1 or origins.dtype.kind != "M":
        raise ValueError(f"{loc.location_id}: origins must be a 1-D datetime64 array")
    if not (origins.shape == cand.shape == pers.shape):
        raise ValueError(
            f"{loc.location_id}: origins, candidate and persistence errors differ in length "
            f"({origins.shape[0]}, {cand.shape[0]}, {pers.shape[0]})"
        )
    if not (np.isfinite(cand).all() and np.isfinite(pers).all()):
        raise ValueError(f"{loc.location_id}: errors contain NaN or inf")
    if origins.shape[0] == 0:
        raise ValueError(f"{loc.location_id}: no origins")
    hours = origins.astype("datetime64[h]").astype(np.int64)
    day = np.floor_divide(hours, _HOURS_PER_DAY)
    block = (day - day.min()) // block_days
    ids, inv = np.unique(block, return_inverse=True)
    k = ids.shape[0]
    n = np.bincount(inv, minlength=k).astype(np.float64)
    c = np.bincount(inv, weights=cand, minlength=k)
    p = np.bincount(inv, weights=pers, minlength=k)
    return n, c, p


def _percentiles(samples: np.ndarray):
    lo, hi = np.percentile(samples, [2.5, 97.5])
    return float(lo), float(hi)


def paired_block_bootstrap(
    locations: Sequence[LocationErrors],
    *,
    block_days: int = 7,
    resamples: int = 10000,
    seed: int,
    return_samples: bool = False,
) -> BootstrapResult:
    if isinstance(block_days, bool) or not isinstance(block_days, (int, np.integer)) or block_days < 1:
        raise ValueError("block_days must be a positive integer")
    if isinstance(resamples, bool) or not isinstance(resamples, (int, np.integer)) or resamples < 1:
        raise ValueError("resamples must be a positive integer")
    locs = list(locations)
    if not locs:
        raise ValueError("at least one location is required")
    data = [_blocks(loc, int(block_days)) for loc in locs]

    total_c = sum(float(c.sum()) for _, c, _ in data)
    total_p = sum(float(p.sum()) for _, _, p in data)
    point = float(_reduction(total_c, total_p))

    rng = np.random.default_rng(seed)
    resamples = int(resamples)
    pooled_c = np.zeros(resamples)
    pooled_p = np.zeros(resamples)
    # Pooled draws, locations in the given order.
    for _, c, p in data:
        idx = rng.integers(0, c.shape[0], size=(resamples, c.shape[0]))
        pooled_c += c[idx].sum(axis=1)
        pooled_p += p[idx].sum(axis=1)
    samples = np.asarray(_reduction(pooled_c, pooled_p), dtype=np.float64)
    lo, hi = _percentiles(samples)
    pooled = IntervalEstimate(point, lo, hi)

    per_location = {}
    for loc, (_, c, p) in zip(locs, data):
        idx = rng.integers(0, c.shape[0], size=(resamples, c.shape[0]))
        s = np.asarray(_reduction(c[idx].sum(axis=1), p[idx].sum(axis=1)), dtype=np.float64)
        l_lo, l_hi = _percentiles(s)
        per_location[loc.location_id] = IntervalEstimate(
            float(_reduction(float(c.sum()), float(p.sum()))), l_lo, l_hi
        )

    return BootstrapResult(
        pooled=pooled,
        per_location=per_location,
        resamples=resamples,
        seed=int(seed),
        block_days=int(block_days),
        numpy_version=np.__version__,
        pooled_samples=samples if return_samples else None,
    )
