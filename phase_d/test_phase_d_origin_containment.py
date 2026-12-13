"""Invariant test for Forecast_Origin containment (Phase D-A).

Property 2: Origin containment
For any Forecast_Origin used in any period (train, validation, test), both the
origin and its target hour (origin + horizon) lie inside that period. Origins
whose target hour falls past the period end are never returned, the last valid
origin is period end - horizon, and the possible-origin count equals an
independent count.
Plain pytest with seeded pseudo-random series; no Hypothesis, no network.

**Validates: Requirements 6.4, 6.9**
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from phase_d.dataset import HourlySeries
from phase_d.splits import Period, build_common_origins

BASE = dt.datetime(2024, 1, 1)
HORIZONS = (1, 3, 6)
SERIES_HOURS = 600
SEEDS = tuple(range(12))
PERIOD_NAMES = ("train", "validation", "test")


def _series(rng: np.random.Generator, n: int = SERIES_HOURS):
    """Random AQI series with ~15% missing values; truth aligned with times."""
    times = np.datetime64(BASE, "h") + np.arange(n).astype("timedelta64[h]")
    aqi = rng.integers(0, 301, size=n).astype(float)
    aqi[rng.random(n) < 0.15] = np.nan
    truth = aqi.copy()
    truth[rng.random(n) < 0.10] = np.nan
    return HourlySeries("loc", times, {"us_aqi": aqi}), truth


def _periods(rng: np.random.Generator, n: int = SERIES_HOURS):
    """Three ordered, non-overlapping periods at random placements (hour offsets)."""
    cuts = np.sort(rng.choice(np.arange(10, n - 10), size=5, replace=False))
    # Period ends are sometimes beyond the data end to exercise absent target rows.
    bounds = [(0, int(cuts[0])), (int(cuts[1]), int(cuts[2])), (int(cuts[3]), int(cuts[4]) + int(rng.integers(0, 20)))]
    return {
        name: (s, e, Period(BASE + dt.timedelta(hours=s), BASE + dt.timedelta(hours=e)))
        for name, (s, e) in zip(PERIOD_NAMES, bounds)
    }


def _hours(arr: np.ndarray) -> np.ndarray:
    return (arr - np.datetime64(BASE, "h")).astype(int)


@pytest.mark.parametrize("seed", SEEDS)
def test_origin_and_target_inside_period(seed: int) -> None:
    rng = np.random.default_rng(seed)
    series, truth = _series(rng)
    for name, (start_h, end_h, period) in _periods(rng).items():
        for horizon in HORIZONS:
            acc = build_common_origins(series, truth, period, horizon, ("us_aqi",))
            hrs = _hours(acc.origins)
            # Both origin and target hour lie inside the inclusive period.
            assert np.all(hrs >= start_h), (name, horizon)
            assert np.all(hrs + horizon <= end_h), (name, horizon)
            # Origins whose target is past the period end are never returned.
            assert not np.any(hrs > end_h - horizon), (name, horizon)
            # Sorted and unique.
            assert np.all(np.diff(hrs) > 0)
            # Independent possible-origin count.
            expected = sum(1 for t in range(start_h, end_h + 1) if t + horizon <= end_h)
            assert acc.possible == expected == max(0, end_h - horizon - start_h + 1)
            assert acc.final <= acc.possible


@pytest.mark.parametrize("seed", SEEDS)
def test_last_valid_origin_is_period_end_minus_horizon(seed: int) -> None:
    """With complete data, the origin set is exactly [start, end - horizon]."""
    rng = np.random.default_rng(1000 + seed)
    n = SERIES_HOURS
    times = np.datetime64(BASE, "h") + np.arange(n).astype("timedelta64[h]")
    full = rng.integers(0, 301, size=n).astype(float)
    series = HourlySeries("loc", times, {"us_aqi": full})
    for _name, (start_h, end_h, period) in _periods(rng, n - 30).items():
        for horizon in HORIZONS:
            acc = build_common_origins(series, full, period, horizon, ("us_aqi",))
            hrs = _hours(acc.origins)
            assert acc.final == acc.possible
            assert hrs[0] == start_h
            assert hrs[-1] == end_h - horizon
            assert list(hrs) == list(range(start_h, end_h - horizon + 1))


@pytest.mark.parametrize("horizon", HORIZONS)
def test_period_shorter_than_horizon_has_no_origins(horizon: int) -> None:
    rng = np.random.default_rng(77)
    series, truth = _series(rng, 100)
    period = Period(BASE + dt.timedelta(hours=10), BASE + dt.timedelta(hours=10 + horizon - 1))
    acc = build_common_origins(series, truth, period, horizon, ("us_aqi",))
    assert acc.possible == 0 and acc.final == 0 and len(acc.origins) == 0
    # Exactly horizon + 1 hours gives exactly one possible origin (the period start).
    period = Period(BASE + dt.timedelta(hours=10), BASE + dt.timedelta(hours=10 + horizon))
    acc = build_common_origins(series, truth, period, horizon, ("us_aqi",))
    assert acc.possible == 1
    assert all(_hours(acc.origins) == 10)
