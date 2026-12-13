"""Boundary examples for invalid-forecast detection and clipping (Req 8.8, 8.12-8.14)."""

import math

import numpy as np
import pytest

from phase_d.forecasts import finalize_forecast


def test_exact_bounds_not_clipped():
    r = finalize_forecast([0, 500, 0.0, 500.0])
    assert r.clipped_count == 0
    assert r.raw_below_min == 0 and r.raw_above_max == 0
    assert list(r.values) == [0.0, 500.0, 0.0, 500.0]


def test_just_outside_bounds_clipped():
    r = finalize_forecast([-0.001, 500.001])
    assert list(r.values) == [0.0, 500.0]
    assert list(r.clipped_mask) == [True, True]
    assert r.raw_below_min == 1 and r.raw_above_max == 1


def test_huge_finite_clipped_to_max():
    r = finalize_forecast([1e308])
    assert r.values[0] == 500.0
    assert r.clipped_count == 1 and r.invalid_count == 0


def test_int_overflow_is_invalid():
    r = finalize_forecast([10**400, 5.0])
    assert list(r.invalid_mask) == [True, False]
    assert math.isnan(r.values[0])
    assert r.clipped_count == 0


def test_none_nan_inf_invalid_not_clipped():
    r = finalize_forecast([None, float("nan"), float("inf"), float("-inf")])
    assert r.invalid_mask.all()
    assert np.isnan(r.values).all()
    assert r.clipped_count == 0
    assert r.raw_below_min == 0 and r.raw_above_max == 0
    assert math.isnan(r.raw_min) and math.isnan(r.raw_max)


def test_raw_statistics_exact():
    r = finalize_forecast([-5.0, -1.0, 0.0, 100.0, 500.0, 501.0, 700.0, 900.5])
    assert r.raw_below_min == 2
    assert r.raw_above_max == 3
    assert r.raw_min == -5.0
    assert r.raw_max == 900.5
    assert list(r.values) == [0.0, 0.0, 0.0, 100.0, 500.0, 500.0, 500.0, 500.0]


def test_clipped_percentage_with_invalid_in_denominator():
    r = finalize_forecast([-1.0, 600.0, 10.0, 20.0, None, float("nan"), 30.0, 40.0])
    assert r.total_count == 8
    assert r.invalid_count == 2
    assert r.clipped_count == 2
    assert r.clipped_percentage == 25.0


def test_empty_input_percentage_zero():
    r = finalize_forecast([])
    assert r.total_count == 0
    assert r.clipped_percentage == 0.0


def test_object_array_with_none():
    r = finalize_forecast(np.array([1.0, None, 600.0], dtype=object))
    assert list(r.invalid_mask) == [False, True, False]
    assert r.values[0] == 1.0 and r.values[2] == 500.0
    assert r.clipped_count == 1


def test_lo_greater_than_hi_raises():
    with pytest.raises(ValueError):
        finalize_forecast([1.0], lo=10.0, hi=5.0)
