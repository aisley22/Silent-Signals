"""Invariant test for the chronological split with embargo (Phase D-A).

Property 1: Chronological split with embargo

For any valid split, every Train timestamp precedes every Validation timestamp,
every Validation timestamp precedes every Test timestamp, and the gap between
adjacent periods is at least the Embargo (max(largest horizon, 24) hours).
Invalid splits (overlap, wrong order, empty period, gap smaller than the
Embargo, embargo_hours smaller than required) raise SplitError.

Plain pytest with seeded pseudo-random layouts; no Hypothesis, no network.

**Validates: Requirements 6.1, 6.2, 6.6**
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from phase_d.errors import SplitError
from phase_d.splits import Period, SplitSpec, required_embargo_hours, validate_split

BASE = dt.datetime(2024, 1, 1)
HORIZON_CHOICES = (1, 6, 24, 48, 72, 168, 200)
N_CASES = 300
NAMES = ("train", "validation", "test")


def _period(start_h: int, end_h: int) -> Period:
    return Period(BASE + dt.timedelta(hours=start_h), BASE + dt.timedelta(hours=end_h))


def _horizons(rng: np.random.Generator) -> list[int]:
    k = int(rng.integers(1, 5))
    return [int(h) for h in rng.choice(HORIZON_CHOICES, size=k, replace=False)]


def _layout(rng, embargo: int, gaps: tuple[int, int]) -> list[tuple[int, int]]:
    """Return (start, end) hour offsets; gap = next first hour - previous last hour."""
    out = []
    start = int(rng.integers(0, 50))
    for i in range(3):
        end = start + int(rng.integers(0, 120))
        out.append((start, end))
        if i < 2:
            start = end + gaps[i]
    return out


def _hours(period: Period) -> np.ndarray:
    return np.arange(period.start64(), period.end64() + np.timedelta64(1, "h"))


def _spec(layout, embargo: int) -> SplitSpec:
    p = [_period(s, e) for s, e in layout]
    return SplitSpec(p[0], p[1], p[2], embargo)


def _valid_case(rng):
    horizons = _horizons(rng)
    required = required_embargo_hours(horizons)
    embargo = required + int(rng.integers(0, 11))
    gaps = tuple(embargo + (0 if rng.random() < 0.3 else int(rng.integers(0, 40))) for _ in range(2))
    return horizons, embargo, _spec(_layout(rng, embargo, gaps), embargo)


def test_required_embargo_is_max_of_largest_horizon_and_24():
    assert required_embargo_hours([1, 6]) == 24
    assert required_embargo_hours([24]) == 24
    assert required_embargo_hours([6, 72]) == 72


def test_valid_splits_are_chronological_with_embargo():
    rng = np.random.default_rng(20240601)
    for _ in range(N_CASES):
        horizons, embargo, spec = _valid_case(rng)
        # independent check on the actual hour sets
        sets = [_hours(p) for _, p in spec.periods()]
        assert all(len(s) > 0 for s in sets)
        for prev, nxt in zip(sets, sets[1:]):
            assert prev.max() < nxt.min()
            assert (nxt.min() - prev.max()) >= np.timedelta64(embargo, "h")
            assert not set(prev.tolist()) & set(nxt.tolist())
        assert embargo >= max(max(horizons), 24)
        validate_split(spec, horizons)  # must accept


def _assert_split_error(spec, horizons, *fragments):
    with pytest.raises(SplitError) as info:
        validate_split(spec, horizons)
    message = str(info.value)
    for fragment in fragments:
        assert fragment in message, message


def test_overlap_is_rejected_naming_periods():
    rng = np.random.default_rng(101)
    for _ in range(N_CASES):
        horizons = _horizons(rng)
        embargo = required_embargo_hours(horizons)
        which = int(rng.integers(0, 2))  # 0: train/validation, 1: validation/test
        # gap <= 0 means next first hour is at or before previous last hour
        overlap = -int(rng.integers(0, 10))
        gaps = [embargo + 5, embargo + 5]
        gaps[which] = overlap
        layout = _layout(rng, embargo, tuple(gaps))
        # keep the later period non-empty
        s, e = layout[which + 1]
        layout[which + 1] = (s, max(e, s + 1))
        _assert_split_error(_spec(layout, embargo), horizons, NAMES[which], NAMES[which + 1])


def test_wrong_order_is_rejected_naming_periods():
    rng = np.random.default_rng(202)
    swaps = [(0, 1), (1, 2), (0, 2)]
    for _ in range(N_CASES):
        horizons = _horizons(rng)
        embargo = required_embargo_hours(horizons) + int(rng.integers(0, 5))
        gap = embargo + int(rng.integers(0, 20))
        periods = [_period(s, e) for s, e in _layout(rng, embargo, (gap, gap))]
        i, j = swaps[int(rng.integers(0, len(swaps)))]
        periods[i], periods[j] = periods[j], periods[i]
        spec = SplitSpec(periods[0], periods[1], periods[2], embargo)
        with pytest.raises(SplitError) as info:
            validate_split(spec, horizons)
        assert any(n in str(info.value) for n in NAMES)
        assert "overlap or are out of order" in str(info.value)


def test_empty_period_is_rejected_naming_period():
    rng = np.random.default_rng(303)
    for _ in range(N_CASES):
        horizons = _horizons(rng)
        embargo = required_embargo_hours(horizons)
        gap = embargo + 3
        periods = [_period(s, e) for s, e in _layout(rng, embargo, (gap, gap))]
        idx = int(rng.integers(0, 3))
        p = periods[idx]
        if rng.random() < 0.5:  # end before start
            periods[idx] = Period(p.start, p.start - dt.timedelta(hours=int(rng.integers(1, 30))))
        else:  # no whole hour inside the range
            hour = p.start.replace(minute=0, second=0, microsecond=0)
            periods[idx] = Period(hour + dt.timedelta(minutes=10), hour + dt.timedelta(minutes=50))
        spec = SplitSpec(periods[0], periods[1], periods[2], embargo)
        _assert_split_error(spec, horizons, f"{NAMES[idx]} period is empty")


def test_gap_smaller_than_embargo_is_rejected_naming_periods():
    rng = np.random.default_rng(404)
    for _ in range(N_CASES):
        horizons = _horizons(rng)
        embargo = required_embargo_hours(horizons) + int(rng.integers(0, 6))
        which = int(rng.integers(0, 2))
        gaps = [embargo + 2, embargo + 2]
        gaps[which] = int(rng.integers(1, embargo))  # 1 .. embargo-1
        spec = _spec(_layout(rng, embargo, tuple(gaps)), embargo)
        _assert_split_error(spec, horizons, NAMES[which], NAMES[which + 1], "embargo")


def test_embargo_hours_below_required_is_rejected():
    rng = np.random.default_rng(505)
    for _ in range(N_CASES):
        horizons = _horizons(rng)
        required = required_embargo_hours(horizons)
        embargo = int(rng.integers(0, required))  # strictly below required
        gap = required + int(rng.integers(0, 20))  # layout itself is generous
        spec = _spec(_layout(rng, embargo, (gap, gap)), embargo)
        _assert_split_error(spec, horizons, "embargo_hours", str(required))
