"""Tests for phase_d.gate (Requirements 9.11-9.13, 9.20, 15.4). No network."""

from __future__ import annotations

import dataclasses
import inspect
import json
import math

import pytest

from phase_d import config, gate
from phase_d.gate import GateResult, Outcome, SelectedCandidateMetrics, evaluate_gate

SHA_A = "a" * 64

RULE_NAMES = (
    "relative_mae_reduction_vs_persistence",
    "ci_lower_bound",
    "not_worse_than_climatology",
    "recall_above_100_at_3h",
    "location_wins",
    "invalid_forecasts",
)
DATA_NAMES = ("test_period_days", "eligible_locations", "events_above_100_at_3h")


def prereg_dict() -> dict:
    return {
        "schema_version": 1,
        "approved_on": "2025-01-15",
        "dataset": {"id": "ds-1", "sha256": SHA_A, "review_approved": True},
        "target": {"variable": "us_aqi", "horizons_hours": [1, 3, 6]},
        "ground_truth": {
            "method": "published_value",
            "table_version": "epa-2024",
            "averaging": {},
            "min_valid_hours": {},
        },
        "splits": {
            "train": ["2023-01-01T00:00:00Z", "2023-12-31T00:00:00Z"],
            "validation": ["2024-01-02T00:00:00Z", "2024-06-30T00:00:00Z"],
            "test": ["2024-07-02T00:00:00Z", "2024-12-31T00:00:00Z"],
            "embargo_hours": 24,
        },
        "origins": {
            "exclusion_reason_order": [
                "origin_aqi_missing",
                "ground_truth_missing",
                "feature_missing",
            ],
            "missing_value_rule": "exclude_origin",
        },
        "clipping": {"min": 0, "max": 500},
        "bootstrap": {"block_days": 7, "resamples": 10000, "seed": 12345},
        "selection": {
            "criterion": "validation_mean_mae",
            "tolerance": 1e-9,
            "tie_breakers": ["fewer_features", "lexicographic_name"],
        },
        "thresholds": {
            "relative_mae_reduction_min": {"1": 0.05, "3": 0.10, "6": 0.15},
            "ci_lower_bound_min": 0,
            "not_worse_than_climatology": True,
            "recall_above_100_max_drop_pp": 2,
            "location_win_fraction_min": {"numerator": 2, "denominator": 3},
            "invalid_forecasts_max": 0,
        },
        "data_requirements": {
            "test_days_min": 90,
            "eligible_location_days_min": 90,
            "eligible_locations_min": 5,
            "events_above_100_min_at_3h": 50,
        },
        "candidates": ["ridge_ar", "ridge_full"],
    }


@pytest.fixture
def prereg(tmp_path):
    p = tmp_path / "prereg.json"
    p.write_text(json.dumps(prereg_dict()), encoding="utf-8")
    return config.load_preregistration(str(p))


def make(n_loc=5, wins=4, **over) -> SelectedCandidateMetrics:
    base = dict(
        test_period_days=90,
        eligible_locations=tuple(f"loc{i}" for i in range(n_loc)),
        events_above_100_at_3h=50,
        candidate_mae={1: 9.0, 3: 12.0, 6: 15.0},
        persistence_mae={1: 10.0, 3: 14.0, 6: 18.0},
        climatology_mae={1: 20.0, 3: 20.0, 6: 20.0},
        relative_mae_reduction={1: 0.06, 3: 0.12, 6: 0.16},
        ci_lower_bound={1: 0.01, 3: 0.02, 6: 0.03},
        recall_above_100_candidate=0.80,
        recall_above_100_persistence=0.81,
        location_wins=wins,
        invalid_forecasts=0,
    )
    base.update(over)
    return SelectedCandidateMetrics(**base)


def failed_rules(res: GateResult) -> set[str]:
    return {c.name for c in res.rule_checks if not c.passed}


def failed_data(res: GateResult) -> set[str]:
    return {c.name for c in res.data_checks if not c.passed}


# ---------------------------------------------------------------- PASS

def test_baseline_passes(prereg):
    res = evaluate_gate(make(), prereg)
    assert res.outcome is Outcome.PASS
    assert not failed_rules(res) and not failed_data(res)


@pytest.mark.parametrize(
    "over",
    [
        {"relative_mae_reduction": {1: 0.05, 3: 0.10, 6: 0.15}},
        {"recall_above_100_candidate": 0.78, "recall_above_100_persistence": 0.80},
        {"location_wins": 4},
        {"candidate_mae": {1: 20.0, 3: 20.0, 6: 20.0}},
    ],
    ids=["reduction-exact", "recall-drop-2pp-exact", "4-of-5-wins", "mae-equals-climatology"],
)
def test_boundary_values_pass(prereg, over):
    assert evaluate_gate(make(**over), prereg).outcome is Outcome.PASS


# ---------------------------------------------------------------- FAIL, one rule at a time

@pytest.mark.parametrize(
    "over, rule",
    [
        ({"relative_mae_reduction": {1: 0.0499, 3: 0.12, 6: 0.16}}, "relative_mae_reduction_vs_persistence"),
        ({"relative_mae_reduction": {1: 0.06, 3: 0.0999, 6: 0.16}}, "relative_mae_reduction_vs_persistence"),
        ({"relative_mae_reduction": {1: 0.06, 3: 0.12, 6: 0.1499}}, "relative_mae_reduction_vs_persistence"),
        ({"ci_lower_bound": {1: 0.0, 3: 0.02, 6: 0.03}}, "ci_lower_bound"),
        ({"ci_lower_bound": {1: 0.01, 3: -0.02, 6: 0.03}}, "ci_lower_bound"),
        ({"candidate_mae": {1: 9.0, 3: 20.01, 6: 15.0}}, "not_worse_than_climatology"),
        (
            {"recall_above_100_candidate": 0.775, "recall_above_100_persistence": 0.80},
            "recall_above_100_at_3h",
        ),
        ({"location_wins": 3}, "location_wins"),
        ({"invalid_forecasts": 1}, "invalid_forecasts"),
    ],
    ids=[
        "reduction-1h", "reduction-3h", "reduction-6h", "ci-zero", "ci-negative",
        "mae-above-climatology", "recall-drop-2.5pp", "3-of-5-wins", "one-invalid",
    ],
)
def test_single_rule_failure_is_fail(prereg, over, rule):
    res = evaluate_gate(make(**over), prereg)
    assert res.outcome is Outcome.FAIL
    assert failed_rules(res) == {rule}
    assert not failed_data(res)


# ---------------------------------------------------------------- INCONCLUSIVE

@pytest.mark.parametrize(
    "kwargs, data",
    [
        ({"test_period_days": 89}, "test_period_days"),
        ({"n_loc": 4, "wins": 3}, "eligible_locations"),
        ({"events_above_100_at_3h": 49}, "events_above_100_at_3h"),
    ],
    ids=["89-days", "4-locations", "49-events"],
)
def test_single_data_failure_is_inconclusive_even_with_perfect_rules(prereg, kwargs, data):
    res = evaluate_gate(make(**kwargs), prereg)
    assert res.outcome is Outcome.INCONCLUSIVE
    assert failed_data(res) == {data}
    assert not failed_rules(res)


def test_data_failure_plus_rule_failure_is_inconclusive_not_fail(prereg):
    res = evaluate_gate(make(test_period_days=89, invalid_forecasts=3, location_wins=1), prereg)
    assert res.outcome is Outcome.INCONCLUSIVE
    assert failed_rules(res) == {"location_wins", "invalid_forecasts"}


def test_data_met_plus_invalid_forecast_is_fail(prereg):
    res = evaluate_gate(make(invalid_forecasts=1), prereg)
    assert not failed_data(res)
    assert res.outcome is Outcome.FAIL


# ---------------------------------------------------------------- unavailable metrics

@pytest.mark.parametrize("missing", [None, math.nan, "absent"])
@pytest.mark.parametrize(
    "field, rule",
    [
        ("relative_mae_reduction", "relative_mae_reduction_vs_persistence"),
        ("ci_lower_bound", "ci_lower_bound"),
        ("candidate_mae", "not_worse_than_climatology"),
        ("climatology_mae", "not_worse_than_climatology"),
    ],
)
def test_unavailable_horizon_metric_fails_rule(prereg, field, rule, missing):
    values = dict(getattr(make(), field))
    if missing == "absent":
        del values[3]
    else:
        values[3] = missing
    res = evaluate_gate(make(**{field: values}), prereg)
    assert res.outcome is Outcome.FAIL
    assert failed_rules(res) == {rule}


@pytest.mark.parametrize("missing", [None, math.nan])
@pytest.mark.parametrize(
    "field", ["recall_above_100_candidate", "recall_above_100_persistence"]
)
def test_unavailable_recall_fails_rule(prereg, field, missing):
    res = evaluate_gate(make(**{field: missing}), prereg)
    assert res.outcome is Outcome.FAIL
    assert failed_rules(res) == {"recall_above_100_at_3h"}


# ---------------------------------------------------------------- required win count

@pytest.mark.parametrize("n, required", [(5, 4), (6, 4), (7, 5)])
def test_required_wins_ceil_two_thirds(prereg, n, required):
    frac = prereg.thresholds.location_win_fraction_min
    assert config.required_location_wins(n, frac) == required
    assert evaluate_gate(make(n_loc=n, wins=required), prereg).outcome is Outcome.PASS
    res = evaluate_gate(make(n_loc=n, wins=required - 1), prereg)
    assert res.outcome is Outcome.FAIL
    assert failed_rules(res) == {"location_wins"}


# ---------------------------------------------------------------- no threshold / clipping inputs

def test_evaluate_gate_signature_is_metrics_and_prereg_only():
    assert list(inspect.signature(evaluate_gate).parameters) == ["metrics", "prereg"]


def test_metrics_have_no_clipping_field():
    names = [f.name for f in dataclasses.fields(SelectedCandidateMetrics)]
    assert not [n for n in names if "clip" in n.lower()]


def test_clipped_share_is_not_a_gate_input(prereg):
    with pytest.raises(TypeError):
        make(clipped_share=0.99)  # no such field: cannot influence the outcome
    with pytest.raises(TypeError):
        evaluate_gate(make(), prereg, clipped_share=0.99)  # type: ignore[call-arg]
    # Identical metrics always give an identical result.
    assert evaluate_gate(make(), prereg) == evaluate_gate(make(), prereg)


# ---------------------------------------------------------------- GateResult content

def test_gate_result_lists_all_checks_with_readable_text(prereg):
    res = evaluate_gate(make(), prereg)
    assert tuple(c.name for c in res.data_checks) == DATA_NAMES
    assert tuple(c.name for c in res.rule_checks) == RULE_NAMES
    for c in res.data_checks + res.rule_checks:
        assert isinstance(c.required, str) and c.required
        assert isinstance(c.observed, str) and c.observed
        assert c.passed is True
    by = {c.name: c for c in res.rule_checks}
    assert "1h >= 5.00%" in by["relative_mae_reduction_vs_persistence"].required
    assert "6h 16.00%" in by["relative_mae_reduction_vs_persistence"].observed
    assert ">= 4 of 5" in by["location_wins"].required
    assert by["location_wins"].observed == "4 wins"
    assert res.data_checks[0].required == ">= 90 days"
    assert res.data_checks[0].observed == "90 days"


def test_unavailable_metric_is_readable_in_observed(prereg):
    res = evaluate_gate(make(ci_lower_bound={1: 0.01, 3: None, 6: 0.03}), prereg)
    ci = next(c for c in res.rule_checks if c.name == "ci_lower_bound")
    assert "not available" in ci.observed and ci.passed is False
