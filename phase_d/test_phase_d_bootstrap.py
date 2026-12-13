"""Invariant tests for phase_d.bootstrap.

Property 9: Paired bootstrap

When the candidate errors equal the persistence errors, every resampled
reduction is exactly 0. A fixed seed gives an identical interval on repeat.
Resampled blocks never cross locations or periods, and the candidate and
persistence errors of one origin are resampled together.

**Validates: Requirements 8.6, 8.10, 11.2**

Plain pytest with seeded NumPy random data. No Hypothesis, no network.
"""
from __future__ import annotations

import inspect
import itertools
import math

import numpy as np
import pytest

from phase_d.bootstrap import (
    BootstrapResult,
    LocationErrors,
    paired_block_bootstrap,
)

RESAMPLES = 300
_START = np.datetime64("2024-03-01T00", "h")


def _origins(day_offsets, hour=6):
    return np.array(
        [_START + np.timedelta64(int(d) * 24 + hour, "h") for d in day_offsets],
        dtype="datetime64[h]",
    )


def _random_locations(seed, same=False):
    """Several locations with different origin counts and day spans."""
    rng = np.random.default_rng(seed)
    locs = []
    for i, (n, span) in enumerate([(40, 30), (17, 9), (55, 50), (8, 15)]):
        days = np.sort(rng.integers(0, span, size=n))
        cand = rng.uniform(0.0, 40.0, size=n)
        cand[rng.random(n) < 0.1] = 0.0
        pers = cand.copy() if same else rng.uniform(1.0, 40.0, size=n)
        locs.append(LocationErrors(f"loc{i}", _origins(days), cand, pers))
    return locs


def _run(locs, seed=7, **kw):
    return paired_block_bootstrap(locs, resamples=RESAMPLES, seed=seed, **kw)


# (1) candidate == persistence -------------------------------------------------
@pytest.mark.parametrize("data_seed", [1, 2, 3])
def test_candidate_equal_persistence_gives_exact_zero(data_seed):
    res = _run(_random_locations(data_seed, same=True), return_samples=True)
    assert res.pooled_samples.shape == (RESAMPLES,)
    assert np.all(res.pooled_samples == 0.0)
    assert res.pooled.point == 0.0
    assert res.pooled.ci_low == 0.0 and res.pooled.ci_high == 0.0
    for est in res.per_location.values():
        assert est.point == 0.0 and est.ci_low == 0.0 and est.ci_high == 0.0


# (2) reproducibility -----------------------------------------------------------
def test_same_seed_gives_identical_result():
    locs = _random_locations(11)
    a = _run(locs, seed=123, return_samples=True)
    b = _run(locs, seed=123, return_samples=True)
    assert a.pooled == b.pooled
    assert a.per_location == b.per_location
    assert (a.resamples, a.seed, a.block_days) == (b.resamples, b.seed, b.block_days)
    assert np.array_equal(a.pooled_samples, b.pooled_samples)


def test_different_seed_changes_interval_on_nondegenerate_data():
    locs = _random_locations(11)
    a = _run(locs, seed=123)
    b = _run(locs, seed=124)
    assert (a.pooled.ci_low, a.pooled.ci_high) != (b.pooled.ci_low, b.pooled.ci_high)
    assert a.pooled.point == b.pooled.point  # the point does not depend on the seed


def test_samples_omitted_unless_requested():
    assert _run(_random_locations(5)).pooled_samples is None


# (3) blocks stay within a location and period ------------------------------------
def test_constant_location_collapses_to_its_own_reduction():
    days = np.arange(0, 30)
    x = LocationErrors("X", _origins(days), np.full(30, 1.0), np.full(30, 2.0))
    y = LocationErrors("Y", _origins(days[:20]), np.full(20, 2.0), np.full(20, 1.0))
    res = _run([x, y], return_samples=True)
    for est, value in ((res.per_location["X"], 0.5), (res.per_location["Y"], -1.0)):
        assert est.point == value
        assert est.ci_low == value and est.ci_high == value
    assert np.all(res.pooled_samples >= -1.0) and np.all(res.pooled_samples <= 0.5)
    assert res.pooled.ci_low < res.pooled.ci_high  # block sizes differ, so pooled varies


def test_single_block_locations_never_exchange_errors():
    # One block each (block_days=7 covers all days): nothing can be resampled
    # except the lone block of each location, so the pooled value is fixed.
    x = LocationErrors("X", _origins([0, 1, 2]), np.full(3, 1.0), np.full(3, 2.0))
    y = LocationErrors("Y", _origins([0, 1, 2, 3, 4]), np.full(5, 2.0), np.full(5, 1.0))
    res = _run([x, y], return_samples=True)
    expected = 1.0 - (3 * 1.0 + 5 * 2.0) / (3 * 2.0 + 5 * 1.0)
    assert np.allclose(res.pooled_samples, expected, rtol=0, atol=1e-15)
    assert math.isclose(res.pooled.point, expected, abs_tol=1e-15)


def test_block_structure_over_fifteen_days_is_7_7_1():
    # One origin per day, days 0..14 -> blocks of 7, 7 and 1 days.
    days = np.arange(15)
    cand = np.ones(15)
    pers = np.array([1.0] * 7 + [3.0] * 7 + [5.0])
    res = _run([LocationErrors("A", _origins(days), cand, pers)], return_samples=True)
    # Independently derived per-block sums (origins, candidate, persistence).
    block_c = [7.0, 7.0, 1.0]
    block_p = [7.0, 21.0, 5.0]
    possible = {
        1.0 - sum(block_c[i] for i in pick) / sum(block_p[i] for i in pick)
        for pick in itertools.product(range(3), repeat=3)
    }
    assert math.isclose(res.pooled.point, 1.0 - 15.0 / 33.0, abs_tol=1e-15)
    for s in res.pooled_samples:
        assert any(math.isclose(s, v, abs_tol=1e-12) for v in possible)
    # Resampling really varies the blocks.
    assert len({round(float(s), 9) for s in res.pooled_samples}) > 3


def test_block_days_one_makes_each_day_a_block():
    days = np.arange(3)
    loc = LocationErrors("A", _origins(days), np.array([1.0, 2.0, 3.0]), np.array([2.0, 2.0, 2.0]))
    res = _run([loc], block_days=1, return_samples=True)
    possible = {
        1.0 - sum([1.0, 2.0, 3.0][i] for i in pick) / 6.0
        for pick in itertools.product(range(3), repeat=3)
    }
    assert res.block_days == 1
    assert all(any(math.isclose(s, v, abs_tol=1e-12) for v in possible) for s in res.pooled_samples)


def test_blocks_are_counted_from_each_locations_own_first_day():
    # The second location starts 100 days later; its blocks still start at its own first day.
    a = LocationErrors("A", _origins([0, 1, 2]), np.full(3, 1.0), np.full(3, 2.0))
    b = LocationErrors("B", _origins([100, 101, 102]), np.full(3, 1.0), np.full(3, 2.0))
    res = _run([a, b], return_samples=True)
    assert np.all(res.pooled_samples == 0.5)  # one block per location, so nothing varies


# (4) pairing preserved -----------------------------------------------------------
def test_candidate_and_persistence_of_one_origin_resampled_together():
    # Origin A (cand 1, pers 2) and origin B (cand 3, pers 1), one block each.
    # Paired draws of two blocks give (2,4), (4,3) or (6,2) only. Any unpaired
    # mixing would also produce values such as 1 - 1/1 = 0 or 1 - 3/2 = -0.5.
    loc = LocationErrors("L", _origins([0, 10]), np.array([1.0, 3.0]), np.array([2.0, 1.0]))
    res = _run([loc], block_days=1, return_samples=True)
    allowed = [0.5, 1.0 - 4.0 / 3.0, -2.0]
    for s in res.pooled_samples:
        assert any(math.isclose(s, v, abs_tol=1e-12) for v in allowed), s
    assert len({round(float(s), 9) for s in res.pooled_samples}) == 3


# (5) validation and signature ----------------------------------------------------
def _loc(cand, pers, n=None):
    n = len(cand) if n is None else n
    return LocationErrors("L", _origins(range(n)), np.array(cand, float), np.array(pers, float))


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_errors_raise(bad):
    with pytest.raises(ValueError):
        _run([_loc([1.0, bad], [1.0, 1.0])])
    with pytest.raises(ValueError):
        _run([_loc([1.0, 1.0], [bad, 1.0])])


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        _run([LocationErrors("L", _origins(range(3)), np.ones(2), np.ones(3))])
    with pytest.raises(ValueError):
        _run([LocationErrors("L", _origins(range(3)), np.ones(3), np.ones(2))])


def test_empty_input_raises():
    with pytest.raises(ValueError):
        _run([])
    with pytest.raises(ValueError):
        _run([LocationErrors("L", _origins([]), np.array([]), np.array([]))])


def test_seed_is_required():
    with pytest.raises(TypeError):
        paired_block_bootstrap([_loc([1.0], [1.0])], resamples=10)  # type: ignore[call-arg]
    seed_param = inspect.signature(paired_block_bootstrap).parameters["seed"]
    assert seed_param.default is inspect.Parameter.empty
    assert seed_param.kind is inspect.Parameter.KEYWORD_ONLY


def test_defaults_are_10000_resamples_and_7_day_blocks():
    params = inspect.signature(paired_block_bootstrap).parameters
    assert params["resamples"].default == 10000
    assert params["block_days"].default == 7
    res = paired_block_bootstrap([_loc([1.0, 2.0], [2.0, 2.0])], seed=1)
    assert isinstance(res, BootstrapResult)
    assert res.resamples == 10000 and res.block_days == 7 and res.seed == 1
    assert res.numpy_version == np.__version__
