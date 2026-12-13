"""Invariant test for the invalid-forecast gate rule (Phase D-A). No network.

Property 8: Invalid forecasts at an eligible location fail the gate

For any Selected_Candidate forecasts with at least one Invalid_Forecast (missing,
NaN, +infinity or -infinity) at an Eligible_Location, and metrics that meet the
data requirements, the gate returns FAIL, and the invalid_forecasts rule check is
the failing one. An Invalid_Forecast at a location that is NOT eligible leaves
the outcome unchanged but stays reported in the per-location metrics. If a data
check fails as well, the outcome is INCONCLUSIVE.

The test runs the real chain: finalize_forecast -> evaluate_method -> pool ->
SelectedCandidateMetrics -> evaluate_gate. Placement is seeded random.

**Validates: Requirements 9.10, 9.21, 9.22**
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from phase_d import config
from phase_d.forecasts import finalize_forecast
from phase_d.gate import Outcome, SelectedCandidateMetrics, evaluate_gate
from phase_d.metrics import evaluate_method, location_table, pool

HORIZONS = (1, 3, 6)
N_ORIGINS = 8
ELIGIBLE = tuple(f"loc{i}" for i in range(5))
INELIGIBLE = "locX"
ALL_LOCS = ELIGIBLE + (INELIGIBLE,)
SEEDS = range(20)
KINDS = {"missing": None, "nan": float("nan"), "+inf": float("inf"), "-inf": float("-inf")}


def _prereg_dict() -> dict:
    sha = "a" * 64
    return {
        "schema_version": 1,
        "approved_on": "2025-01-15",
        "dataset": {"id": "ds-1", "sha256": sha, "review_approved": True},
        "target": {"variable": "us_aqi", "horizons_hours": [1, 3, 6]},
        "ground_truth": {"method": "published_value", "table_version": "epa-2024",
                         "averaging": {}, "min_valid_hours": {}},
        "splits": {
            "train": ["2023-01-01T00:00:00Z", "2023-12-31T00:00:00Z"],
            "validation": ["2024-01-02T00:00:00Z", "2024-06-30T00:00:00Z"],
            "test": ["2024-07-02T00:00:00Z", "2024-12-31T00:00:00Z"],
            "embargo_hours": 24,
        },
        "origins": {"exclusion_reason_order": ["origin_aqi_missing", "ground_truth_missing",
                                               "feature_missing"],
                    "missing_value_rule": "exclude_origin"},
        "clipping": {"min": 0, "max": 500},
        "bootstrap": {"block_days": 7, "resamples": 10000, "seed": 12345},
        "selection": {"criterion": "validation_mean_mae", "tolerance": 1e-9,
                      "tie_breakers": ["fewer_features", "lexicographic_name"]},
        "thresholds": {
            "relative_mae_reduction_min": {"1": 0.05, "3": 0.10, "6": 0.15},
            "ci_lower_bound_min": 0,
            "not_worse_than_climatology": True,
            "recall_above_100_max_drop_pp": 2,
            "location_win_fraction_min": {"numerator": 2, "denominator": 3},
            "invalid_forecasts_max": 0,
        },
        "data_requirements": {"test_days_min": 90, "eligible_location_days_min": 90,
                              "eligible_locations_min": 5, "events_above_100_min_at_3h": 50},
        "candidates": ["ridge_ar", "ridge_full"],
    }


@pytest.fixture
def prereg(tmp_path):
    p = tmp_path / "prereg.json"
    p.write_text(json.dumps(_prereg_dict()), encoding="utf-8")
    return config.load_preregistration(str(p))


def _build(seed: int, invalid_at: str | None, kind: str | None, horizon: int | None = None):
    """Raw forecasts per (location, horizon) with at most one invalid value.

    Returns (per_location_results, placement) where per_location_results maps
    location -> {horizon: MethodMetrics}.
    """
    rng = np.random.default_rng(seed)
    truth = {(loc, h): rng.uniform(20.0, 180.0, N_ORIGINS) for loc in ALL_LOCS for h in HORIZONS}
    raw = {k: (v + rng.normal(0.0, 5.0, N_ORIGINS)).astype(object) for k, v in truth.items()}
    placement = None
    if invalid_at is not None:
        h = horizon if horizon is not None else int(rng.choice(HORIZONS))
        origin = int(rng.integers(N_ORIGINS))
        raw[(invalid_at, h)][origin] = KINDS[kind]
        placement = (invalid_at, h, origin)
    results = {}
    for loc in ALL_LOCS:
        results[loc] = {}
        for h in HORIZONS:
            fc = finalize_forecast(raw[(loc, h)])
            results[loc][h] = evaluate_method(truth[(loc, h)], fc.values)
    return results, placement


def _selected_metrics(results, **over) -> SelectedCandidateMetrics:
    """Perfect rule inputs; invalid_forecasts counted over ELIGIBLE locations only."""
    invalid = sum(
        pool({loc: results[loc][h] for loc in ALL_LOCS}, ELIGIBLE).invalid_count
        for h in HORIZONS
    )
    base = dict(
        test_period_days=90,
        eligible_locations=ELIGIBLE,
        events_above_100_at_3h=50,
        candidate_mae={1: 9.0, 3: 12.0, 6: 15.0},
        persistence_mae={1: 10.0, 3: 14.0, 6: 18.0},
        climatology_mae={1: 20.0, 3: 20.0, 6: 20.0},
        relative_mae_reduction={1: 0.06, 3: 0.12, 6: 0.16},
        ci_lower_bound={1: 0.01, 3: 0.02, 6: 0.03},
        recall_above_100_candidate=0.80,
        recall_above_100_persistence=0.81,
        location_wins=4,
        invalid_forecasts=invalid,
    )
    base.update(over)
    return SelectedCandidateMetrics(**base)


def _failed(checks) -> set[str]:
    return {c.name for c in checks if not c.passed}


@pytest.mark.parametrize("kind", list(KINDS))
@pytest.mark.parametrize("seed", SEEDS)
def test_invalid_at_eligible_location_fails_gate(prereg, kind, seed):
    rng = np.random.default_rng(1000 + seed)
    loc = ELIGIBLE[int(rng.integers(len(ELIGIBLE)))]
    results, (_, h, _) = _build(seed, loc, kind)
    assert results[loc][h].invalid_count == 1
    assert pool({k: v[h] for k, v in results.items()}, ELIGIBLE).mae is None
    m = _selected_metrics(results)
    assert m.invalid_forecasts == 1
    res = evaluate_gate(m, prereg)
    assert res.outcome is Outcome.FAIL
    assert _failed(res.data_checks) == set()
    assert _failed(res.rule_checks) == {"invalid_forecasts"}


@pytest.mark.parametrize("kind", list(KINDS))
@pytest.mark.parametrize("seed", SEEDS)
def test_invalid_at_ineligible_location_leaves_outcome_but_is_reported(prereg, kind, seed):
    clean, _ = _build(seed, None, None)
    base = evaluate_gate(_selected_metrics(clean), prereg)
    assert base.outcome is Outcome.PASS

    results, (loc, h, _) = _build(seed, INELIGIBLE, kind)
    assert loc == INELIGIBLE
    m = _selected_metrics(results)
    assert m.invalid_forecasts == 0
    res = evaluate_gate(m, prereg)
    assert res.outcome is Outcome.PASS
    assert res == base

    # Reported: per-location metrics and the 3-hour location table keep the count.
    assert results[INELIGIBLE][h].invalid_count == 1
    assert results[INELIGIBLE][h].mae is None
    if h == 3:
        rows = location_table({k: (v[3], v[3]) for k, v in results.items()}, ELIGIBLE)
        row = next(r for r in rows if r.location == INELIGIBLE)
        assert row.candidate_invalid_count == 1
        assert not row.eligible
    # Pooled metrics ignore the ineligible location.
    pooled = pool({k: v[h] for k, v in results.items()}, ELIGIBLE)
    assert pooled.invalid_count == 0
    assert pooled.mae is not None
    assert pooled.locations == tuple(sorted(ELIGIBLE))


@pytest.mark.parametrize("kind", list(KINDS))
def test_ineligible_invalid_reported_in_location_table_at_3h(kind):
    results, (loc, h, _) = _build(7, INELIGIBLE, kind, horizon=3)
    rows = location_table({k: (v[3], v[3]) for k, v in results.items()}, ELIGIBLE)
    counts = {r.location: r.candidate_invalid_count for r in rows}
    assert counts[INELIGIBLE] == 1
    assert all(counts[e] == 0 for e in ELIGIBLE)


@pytest.mark.parametrize("kind", list(KINDS))
@pytest.mark.parametrize("seed", range(5))
def test_invalid_with_failed_data_check_is_inconclusive(prereg, kind, seed):
    results, _ = _build(seed, ELIGIBLE[seed % len(ELIGIBLE)], kind)
    m = _selected_metrics(results, test_period_days=89)
    assert m.invalid_forecasts == 1
    res = evaluate_gate(m, prereg)
    assert res.outcome is Outcome.INCONCLUSIVE
    assert _failed(res.data_checks) == {"test_period_days"}
    assert "invalid_forecasts" in _failed(res.rule_checks)


def test_invalid_count_is_across_all_horizons_and_locations(prereg):
    results, _ = _build(3, None, None)
    # one invalid per kind at four distinct eligible (location, horizon) cells
    rng = np.random.default_rng(3)
    for (loc, h), kind in zip([(ELIGIBLE[0], 1), (ELIGIBLE[1], 3), (ELIGIBLE[2], 6),
                               (ELIGIBLE[3], 3)], KINDS):
        truth = rng.uniform(20.0, 180.0, N_ORIGINS)
        raw = list(truth)
        raw[2] = KINDS[kind]
        results[loc][h] = evaluate_method(truth, finalize_forecast(raw).values)
    m = _selected_metrics(results)
    assert m.invalid_forecasts == 4
    res = evaluate_gate(m, prereg)
    assert res.outcome is Outcome.FAIL
    assert _failed(res.rule_checks) == {"invalid_forecasts"}
