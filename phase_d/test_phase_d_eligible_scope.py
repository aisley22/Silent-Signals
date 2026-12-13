"""Invariant test for Property 7 (seeded random location sets, plain pytest).

Property 7: Eligible-location scope

For any test data, only locations with Common_Origin_Set origins at the 3-hour
Horizon on at least 90 distinct UTC days contribute to the pooled gate
statistics, the pooled event count, the bootstrap and the Location_Win count.
The required win count is ceil(2N/3) for N Eligible_Locations, and the set of
Eligible_Locations does not depend on the forecast values, including forecasts
that contain Invalid_Forecasts.

**Validates: Requirements 9.8, 9.9, 8.9, 8.11, 8.16, 8.17**
"""
from __future__ import annotations

import math
from fractions import Fraction

import numpy as np
import pytest

from phase_d.bootstrap import LocationErrors, paired_block_bootstrap
from phase_d.config import required_location_wins
from phase_d.metrics import count_location_wins, evaluate_method, location_table, pool
from phase_d.splits import OriginAccounting, eligible_locations

SEEDS = tuple(range(12))
START = np.datetime64("2024-01-01T00", "h")


def _accounting(days: int, rng: np.random.Generator) -> OriginAccounting:
    """Origins on exactly ``days`` distinct UTC days (1-3 hourly origins per day)."""
    chunks = []
    for d in range(days):
        hours = np.sort(rng.choice(24, size=int(rng.integers(1, 4)), replace=False))
        chunks.append(START + np.timedelta64(d * 24, "h") + hours.astype("timedelta64[h]"))
    origins = np.concatenate(chunks)
    return OriginAccounting(possible=len(origins), final=len(origins),
                            excluded_by_reason={}, origins=origins)


def _scenario(seed: int):
    rng = np.random.default_rng(seed)
    n_loc = int(rng.integers(3, 10))
    acc, truth, pers, cand = {}, {}, {}, {}
    for i in range(n_loc):
        loc = f"loc{i:02d}"
        days = int(rng.integers(85, 96))
        acc[loc] = _accounting(days, rng)
        n = len(acc[loc].origins)
        y = rng.integers(0, 300, size=n).astype(float)
        truth[loc] = y
        pers[loc] = np.clip(y + rng.normal(0, 40, n), 0, 500).round()
        cand[loc] = np.clip(y + rng.normal(0, 30, n), 0, 500).round()
    return acc, truth, pers, cand


def _independent_eligible(acc) -> tuple:
    out = []
    for loc, a in acc.items():
        days = {int(h.astype("datetime64[D]").astype(np.int64)) for h in a.origins}
        if len(days) >= 90:
            out.append(loc)
    return tuple(sorted(out))


def _evaluate(truth, pers, cand):
    return ({k: evaluate_method(truth[k], pers[k]) for k in truth},
            {k: evaluate_method(truth[k], cand[k]) for k in truth})


def _bootstrap_input(eligible, acc, truth, pers, cand):
    return [LocationErrors(loc, acc[loc].origins,
                           np.abs(cand[loc] - truth[loc]),
                           np.abs(pers[loc] - truth[loc]))
            for loc in eligible]


def _pooled_summary(eligible, acc, truth, pers, cand):
    pm, cm = _evaluate(truth, pers, cand)
    rows = location_table({k: (pm[k], cm[k]) for k in truth}, eligible)
    out = []
    for res in (pool(pm, eligible), pool(cm, eligible)):
        out.append((res.locations, res.n_origins, res.mae, res.rmse, res.category_accuracy,
                    res.recall_above_100, res.events_above_100, res.invalid_count))
    return out, count_location_wins(rows, eligible)


def _scramble_ineligible(eligible, truth, pers, cand, rng, mode):
    t2, p2, c2 = dict(truth), dict(pers), dict(cand)
    for loc in truth:
        if loc in eligible:
            continue
        n = len(truth[loc])
        t2[loc] = rng.integers(0, 500, size=n).astype(float)
        if mode == "nan":
            p2[loc] = np.full(n, np.nan)
            c2[loc] = np.full(n, np.nan)
        else:
            p2[loc] = rng.integers(0, 500, size=n).astype(float)
            c2[loc] = np.zeros(n)  # a candidate that would win everywhere
    return t2, p2, c2


@pytest.mark.parametrize("seed", SEEDS)
def test_eligible_matches_independent_day_count(seed):
    acc, *_ = _scenario(seed)
    assert eligible_locations(acc) == _independent_eligible(acc)


def test_boundary_89_90_91_days():
    rng = np.random.default_rng(1)
    acc = {f"d{d}": _accounting(d, rng) for d in (89, 90, 91)}
    assert eligible_locations(acc) == ("d90", "d91")


def test_scenarios_cover_both_eligible_and_ineligible():
    kinds = set()
    for seed in SEEDS:
        acc, *_ = _scenario(seed)
        el = eligible_locations(acc)
        kinds.add((0 < len(el) < len(acc)))
    assert kinds == {True}


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("mode", ["nan", "random"])
def test_pooled_stats_and_wins_ignore_ineligible(seed, mode):
    acc, truth, pers, cand = _scenario(seed)
    eligible = eligible_locations(acc)
    base = _pooled_summary(eligible, acc, truth, pers, cand)

    # Recompute over ONLY the eligible locations, with ineligible ones absent.
    only = lambda d: {k: v for k, v in d.items() if k in eligible}
    assert _pooled_summary(eligible, acc, only(truth), only(pers), only(cand)) == base
    assert base[0][1][1] == sum(len(truth[k]) for k in eligible)
    assert base[0][1][6] == sum(int(np.count_nonzero(truth[k] > 100)) for k in eligible)

    rng = np.random.default_rng(1000 + seed)
    t2, p2, c2 = _scramble_ineligible(eligible, truth, pers, cand, rng, mode)
    changed = _pooled_summary(eligible, acc, t2, p2, c2)
    assert changed == base


@pytest.mark.parametrize("seed", SEEDS)
def test_bootstrap_input_unaffected_by_ineligible(seed):
    acc, truth, pers, cand = _scenario(seed)
    eligible = eligible_locations(acc)
    inp = _bootstrap_input(eligible, acc, truth, pers, cand)
    assert tuple(l.location_id for l in inp) == eligible
    rng = np.random.default_rng(2000 + seed)
    t2, p2, c2 = _scramble_ineligible(eligible, truth, pers, cand, rng, "random")
    inp2 = _bootstrap_input(eligible, acc, t2, p2, c2)
    r1 = paired_block_bootstrap(inp, resamples=200, seed=7)
    r2 = paired_block_bootstrap(inp2, resamples=200, seed=7)
    assert r1.pooled == r2.pooled
    assert r1.per_location == r2.per_location
    assert set(r1.per_location) == set(eligible)


@pytest.mark.parametrize("n", range(1, 51))
def test_required_win_count_is_ceil_two_thirds(n):
    assert required_location_wins(n, Fraction(2, 3)) == math.ceil(2 * n / 3)
    assert required_location_wins(n, Fraction(2, 3)) == -(-2 * n // 3)


@pytest.mark.parametrize("seed", SEEDS)
def test_eligibility_independent_of_forecast_values(seed):
    acc, truth, pers, cand = _scenario(seed)
    before = eligible_locations(acc)
    rng = np.random.default_rng(3000 + seed)
    # Forecast sets: all valid, and with invalid (NaN) values injected anywhere.
    for variant in range(3):
        c = {k: v.copy() for k, v in cand.items()}
        if variant:
            for k in c:
                mask = rng.random(len(c[k])) < (0.05 if variant == 1 else 1.0)
                c[k][mask] = np.nan
        _evaluate(truth, pers, c)  # evaluating forecasts must not touch accounting
        assert eligible_locations(acc) == before
    # Invalid forecasts at an eligible location make its pooled primary metrics
    # unavailable but leave it eligible.
    el = before
    if el:
        c = {k: v.copy() for k, v in cand.items()}
        c[el[0]][0] = np.nan
        _, cm = _evaluate(truth, pers, c)
        pooled = pool(cm, el)
        assert pooled.invalid_count == 1 and pooled.mae is None
        assert pooled.locations == el
        assert eligible_locations(acc) == el
