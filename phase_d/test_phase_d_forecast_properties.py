"""Invariant test for the forecast clipping and invalid handling.

Property 6: Clipping and invalid handling

For any raw forecast vector, every finite value ends in 0..500, every missing,
NaN, +inf or -inf value stays invalid and is never clipped, the invalid count
equals the number of non-finite or missing raw values, the clipped count equals
the number of finite values that changed, and the raw out-of-range statistics
are computed from the raw values.

Validates: Requirements 8.8, 8.12, 8.13, 8.14, 8.15, 10.16
"""

from __future__ import annotations

import math

import numpy as np

from phase_d.forecasts import finalize_forecast

LO, HI = 0.0, 500.0
N_VECTORS = 300


def _random_vector(rng: np.random.Generator) -> list:
    n = int(rng.integers(0, 60))
    out: list = []
    for _ in range(n):
        kind = int(rng.integers(0, 9))
        if kind == 0:
            out.append(None)
        elif kind == 1:
            out.append(float("nan"))
        elif kind == 2:
            out.append(float("inf"))
        elif kind == 3:
            out.append(float("-inf"))
        elif kind == 4:
            out.append(float(rng.choice([1e308, -1e308, 1e15, -1e15])))
        elif kind == 5:
            out.append(float(rng.choice([0.0, 500.0, -0.0, 500.0000001, -1e-9, 499.9999999])))
        elif kind == 6:
            out.append(float(rng.uniform(-100.0, 0.0)))
        elif kind == 7:
            out.append(float(rng.uniform(500.0, 1000.0)))
        else:
            out.append(float(rng.uniform(0.0, 500.0)))
    return out


def _is_invalid(v) -> bool:
    return v is None or not math.isfinite(v)


def test_property_6_clipping_and_invalid_handling():
    for seed in range(N_VECTORS):
        rng = np.random.default_rng(seed)
        raw = _random_vector(rng)
        res = finalize_forecast(raw)

        invalid = [_is_invalid(v) for v in raw]
        finite = [v for v in raw if not _is_invalid(v)]

        assert res.total_count == len(raw)
        assert res.invalid_count == sum(invalid)
        assert list(res.invalid_mask) == invalid

        exp_below = sum(1 for v in finite if v < LO)
        exp_above = sum(1 for v in finite if v > HI)
        assert res.raw_below_min == exp_below
        assert res.raw_above_max == exp_above
        assert res.clipped_count == sum(
            1 for v in finite if min(max(v, LO), HI) != v
        )
        assert res.clipped_count == exp_below + exp_above

        for v, bad, out, clipped in zip(raw, invalid, res.values, res.clipped_mask):
            if bad:
                assert math.isnan(out)
                assert not clipped
            else:
                assert LO <= out <= HI
                assert out == min(max(v, LO), HI)

        if finite:
            assert res.raw_min == min(finite)
            assert res.raw_max == max(finite)
        else:
            assert math.isnan(res.raw_min) and math.isnan(res.raw_max)

        expected_pct = 0.0 if not raw else res.clipped_count / len(raw) * 100.0
        assert res.clipped_percentage == expected_pct


def test_all_invalid_vector_has_no_clipping_and_no_raw_statistics():
    res = finalize_forecast([None, float("nan"), float("inf"), float("-inf")])
    assert res.invalid_count == 4
    assert res.clipped_count == 0
    assert res.raw_below_min == 0 and res.raw_above_max == 0
    assert math.isnan(res.raw_min) and math.isnan(res.raw_max)
