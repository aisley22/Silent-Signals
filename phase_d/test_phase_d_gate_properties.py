"""Invariant test for the Decision_Gate.

Property 10: Gate semantics

For any metrics and thresholds, the gate returns PASS only when every data check
and every rule check passes, returns INCONCLUSIVE whenever a data check fails,
and returns FAIL otherwise. A FAIL is never turned into INCONCLUSIVE, PASS is
never returned with a failed data check, and a threshold cannot be altered after
metrics exist.

**Validates: Requirements 9.11, 9.12, 9.13, 9.16, 9.17**

Plain pytest with seeded pseudo-random inputs (numpy default_rng). No
Hypothesis, no network. The expected outcome is computed here from the approved
thresholds, written as constants, and never by calling gate code.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import math

import numpy as np
import pytest

from phase_d import config
from phase_d.errors import PreregistrationError
from phase_d.gate import Outcome, SelectedCandidateMetrics, evaluate_gate

SHA_A = "a" * 64
HORIZONS = (1, 3, 6)

# Approved thresholds, restated independently of the gate.
DAYS_MIN = 90
LOCATIONS_MIN = 5
EVENTS_MIN = 50
REDUCTION_BP_MIN = {1: 500, 3: 1000, 6: 1500}  # basis points
RECALL_DROP_PERMILLE_MAX = 20  # 2 pp
WIN_NUM, WIN_DEN = 2, 3
INVALID_MAX = 0

DATA_NAMES = ("test_period_days", "eligible_locations", "events_above_100_at_3h")
RULE_NAMES = (
    "relative_mae_reduction_vs_persistence",
    "ci_lower_bound",
    "not_worse_than_climatology",
    "recall_above_100_at_3h",
    "location_wins",
    "invalid_forecasts",
)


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


def load(tmp_path, raw: dict, name: str = "prereg.json"):
    p = tmp_path / name
    p.write_text(json.dumps(raw), encoding="utf-8")
    return config.load_preregistration(str(p))


@pytest.fixture
def prereg(tmp_path):
    return load(tmp_path, prereg_dict())


def make(**over) -> SelectedCandidateMetrics:
    base = dict(
        test_period_days=90,
        eligible_locations=tuple(f"loc{i}" for i in range(5)),
        events_above_100_at_3h=50,
        candidate_mae={1: 9.0, 3: 12.0, 6: 15.0},
        persistence_mae={1: 10.0, 3: 14.0, 6: 18.0},
        climatology_mae={1: 20.0, 3: 20.0, 6: 20.0},
        relative_mae_reduction={1: 0.06, 3: 0.12, 6: 0.16},
        ci_lower_bound={1: 0.01, 3: 0.02, 6: 0.03},
        recall_above_100_candidate=0.80,
        recall_above_100_persistence=0.81,
        location_wins=4,
        invalid_forecasts=0,
    )
    base.update(over)
    return SelectedCandidateMetrics(**base)


def names_failed(checks) -> set[str]:
    return {c.name for c in checks if not c.passed}


def ceil_win(n: int, num: int = WIN_NUM, den: int = WIN_DEN) -> int:
    return -((-num * n) // den)


def random_case(rng, red_min=REDUCTION_BP_MIN, drop_max=RECALL_DROP_PERMILLE_MAX,
                days_min=DAYS_MIN, locs_min=LOCATIONS_MIN, events_min=EVENTS_MIN,
                num=WIN_NUM, den=WIN_DEN, inv_max=INVALID_MAX, clim_on=True):
    """Return (metrics, expected_data_failed, expected_rule_failed)."""
    good = rng.random() < 0.4  # in "good" mode only passing values are drawn
    rare = 0.0 if good else 0.08

    def pick(options, passing):
        pool = [o for o in options if passing(o)] if good else options
        return int(rng.choice(pool))
    days = pick([days_min - 5, days_min - 1, days_min, days_min + 1, days_min + 5], lambda v: v >= days_min)
    n_loc = pick(list(range(max(locs_min - 2, 0), locs_min + 3)), lambda v: v >= locs_min)
    events = pick([events_min - 5, events_min - 1, events_min, events_min + 1, events_min + 5], lambda v: v >= events_min)

    red, ci, cand, clim = {}, {}, {}, {}
    rel_ok = ci_ok = clim_ok = True
    for h in HORIZONS:
        need = red_min[h]
        bp = pick([need - 100, need - 1, need, need + 1, need + 100, -1], lambda v: v >= need)
        if rng.random() < rare:
            red[h] = None if rng.random() < 0.5 else float("nan")
            rel_ok = False
        else:
            red[h] = bp / 10000.0
            rel_ok = rel_ok and bp >= need

        ci_bp = pick([-50, -1, 0, 1, 50], lambda v: v > 0)
        if rng.random() < rare:
            ci[h] = None if rng.random() < 0.5 else float("nan")
            ci_ok = False
        else:
            ci[h] = ci_bp / 10000.0
            ci_ok = ci_ok and ci_bp > 0

        base = 20
        cand_v = pick([base - 1, base, base + 1], lambda v: v <= base)
        cand[h] = float(cand_v)
        clim[h] = float(base)
        if rng.random() < rare:
            cand[h] = None
            clim_ok = False
        else:
            clim_ok = clim_ok and cand_v <= base
    if not clim_on:
        clim_ok = True

    rc_pm = int(rng.integers(700, 900))
    drop_pm = pick([drop_max - 5, drop_max - 1, drop_max, drop_max + 1, drop_max + 5, -10], lambda v: v <= drop_max)
    rp_pm = rc_pm + drop_pm
    rc, rp = rc_pm / 1000.0, rp_pm / 1000.0
    recall_ok = drop_pm <= drop_max
    r = rng.random() if not good else 1.0
    if r < 0.06:
        rc, recall_ok = None, False
    elif r < 0.12:
        rp, recall_ok = float("nan"), False

    wins_need = ceil_win(n_loc, num, den)
    wins = pick([max(wins_need - 1, 0), wins_need, wins_need + 1], lambda v: v >= wins_need)
    wins_ok = wins >= wins_need
    invalid = pick([0, 0, 1], lambda v: v <= inv_max)
    inv_ok = invalid <= inv_max

    metrics = SelectedCandidateMetrics(
        test_period_days=days,
        eligible_locations=tuple(f"loc{i}" for i in range(n_loc)),
        events_above_100_at_3h=events,
        candidate_mae=cand,
        persistence_mae={h: 25.0 for h in HORIZONS},
        climatology_mae=clim,
        relative_mae_reduction=red,
        ci_lower_bound=ci,
        recall_above_100_candidate=rc,
        recall_above_100_persistence=rp,
        location_wins=wins,
        invalid_forecasts=invalid,
    )
    data_failed = set()
    if days < days_min:
        data_failed.add("test_period_days")
    if n_loc < locs_min:
        data_failed.add("eligible_locations")
    if events < events_min:
        data_failed.add("events_above_100_at_3h")
    rule_failed = set()
    for ok, name in (
        (rel_ok, "relative_mae_reduction_vs_persistence"),
        (ci_ok, "ci_lower_bound"),
        (clim_ok, "not_worse_than_climatology"),
        (recall_ok, "recall_above_100_at_3h"),
        (wins_ok, "location_wins"),
        (inv_ok, "invalid_forecasts"),
    ):
        if not ok:
            rule_failed.add(name)
    return metrics, data_failed, rule_failed


def expected_outcome(data_failed, rule_failed) -> Outcome:
    if data_failed:
        return Outcome.INCONCLUSIVE
    if rule_failed:
        return Outcome.FAIL
    return Outcome.PASS


def check_case(metrics, data_failed, rule_failed, prereg, seen):
    res = evaluate_gate(metrics, prereg)
    assert tuple(c.name for c in res.data_checks) == DATA_NAMES
    assert tuple(c.name for c in res.rule_checks) == RULE_NAMES
    assert names_failed(res.data_checks) == data_failed
    assert names_failed(res.rule_checks) == rule_failed
    exp = expected_outcome(data_failed, rule_failed)
    assert res.outcome is exp
    # Restated invariants.
    all_data = all(c.passed for c in res.data_checks)
    all_rule = all(c.passed for c in res.rule_checks)
    assert (res.outcome is Outcome.PASS) == (all_data and all_rule)
    if not all_data:
        assert res.outcome is Outcome.INCONCLUSIVE
    if all_data and not all_rule:
        assert res.outcome is Outcome.FAIL
    seen[res.outcome] += 1


@pytest.mark.parametrize("seed", [10, 11, 12, 13])
def test_gate_semantics_with_approved_thresholds(seed, prereg):
    rng = np.random.default_rng(seed)
    seen = {o: 0 for o in Outcome}
    for _ in range(600):
        check_case(*random_case(rng), prereg, seen)
    assert all(v > 0 for v in seen.values()), seen


def test_gate_semantics_with_pass_biased_cases(prereg):
    """Mostly-passing combinations so that single-check failures are exercised."""
    rng = np.random.default_rng(2024)
    seen = {o: 0 for o in Outcome}
    for _ in range(600):
        metrics = make(
            test_period_days=int(rng.choice([89, 90, 91, 95])),
            events_above_100_at_3h=int(rng.choice([49, 50, 51])),
            location_wins=int(rng.choice([3, 4, 5])),
            invalid_forecasts=int(rng.choice([0, 0, 0, 1])),
            recall_above_100_persistence=float(rng.choice([0.81, 0.82, 0.83])),
            ci_lower_bound={1: 0.01, 3: float(rng.choice([-0.01, 0.0, 0.02])), 6: 0.03},
        )
        data_failed = set()
        if metrics.test_period_days < DAYS_MIN:
            data_failed.add("test_period_days")
        if metrics.events_above_100_at_3h < EVENTS_MIN:
            data_failed.add("events_above_100_at_3h")
        rule_failed = set()
        if metrics.location_wins < ceil_win(5):
            rule_failed.add("location_wins")
        if metrics.invalid_forecasts > INVALID_MAX:
            rule_failed.add("invalid_forecasts")
        if round((metrics.recall_above_100_persistence - 0.80) * 1000) > RECALL_DROP_PERMILLE_MAX:
            rule_failed.add("recall_above_100_at_3h")
        if metrics.ci_lower_bound[3] <= 0:
            rule_failed.add("ci_lower_bound")
        check_case(metrics, data_failed, rule_failed, prereg, seen)
    assert all(v > 0 for v in seen.values()), seen


def test_gate_semantics_with_varied_loaded_thresholds(tmp_path):
    """Thresholds come from the loaded file; the expectation uses the same values."""
    rng = np.random.default_rng(777)
    for i in range(12):
        days_min = int(rng.choice([60, 90, 120]))
        locs_min = int(rng.choice([3, 5, 8]))
        events_min = int(rng.choice([20, 50, 80]))
        red_min = {h: int(rng.choice([300, 500, 1000, 1500])) for h in HORIZONS}
        drop_max = int(rng.choice([0, 20, 50]))
        num, den = [(1, 2), (2, 3), (3, 4), (1, 1)][int(rng.integers(0, 4))]
        inv_max = int(rng.choice([0, 1]))
        raw = prereg_dict()
        raw["thresholds"]["relative_mae_reduction_min"] = {str(h): red_min[h] / 10000.0 for h in HORIZONS}
        raw["thresholds"]["recall_above_100_max_drop_pp"] = drop_max / 10.0
        raw["thresholds"]["location_win_fraction_min"] = {"numerator": num, "denominator": den}
        raw["thresholds"]["invalid_forecasts_max"] = inv_max
        raw["data_requirements"].update(
            test_days_min=days_min, eligible_locations_min=locs_min,
            events_above_100_min_at_3h=events_min,
        )
        prereg = load(tmp_path, raw, f"p{i}.json")
        seen = {o: 0 for o in Outcome}
        for _ in range(150):
            metrics, df, rf = random_case(
                rng, red_min=red_min, drop_max=drop_max, days_min=days_min,
                locs_min=locs_min, events_min=events_min, num=num, den=den,
                inv_max=inv_max,
            )
            check_case(metrics, df, rf, prereg, seen)


def test_climatology_switch_read_only_from_file(tmp_path):
    raw = prereg_dict()
    raw["thresholds"]["not_worse_than_climatology"] = False
    prereg = load(tmp_path, raw)
    rng = np.random.default_rng(5)
    seen = {o: 0 for o in Outcome}
    for _ in range(300):
        check_case(*random_case(rng, clim_on=False), prereg, seen)


def test_known_boundary_cases(prereg):
    assert evaluate_gate(make(), prereg).outcome is Outcome.PASS
    # A failing rule check never becomes INCONCLUSIVE.
    assert evaluate_gate(make(location_wins=3), prereg).outcome is Outcome.FAIL
    # A failing data check wins over a failing rule check, and is never PASS.
    res = evaluate_gate(make(test_period_days=89, location_wins=0, invalid_forecasts=1), prereg)
    assert res.outcome is Outcome.INCONCLUSIVE
    assert names_failed(res.data_checks) == {"test_period_days"}
    assert {"location_wins", "invalid_forecasts"} <= names_failed(res.rule_checks)


# Threshold immutability (Requirements 9.16, 9.17).

def test_preregistration_and_thresholds_are_frozen(prereg):
    for obj, field in (
        (prereg, "thresholds"),
        (prereg.thresholds, "ci_lower_bound_min"),
        (prereg.thresholds, "invalid_forecasts_max"),
        (prereg.thresholds, "location_win_fraction_min"),
        (prereg.data_requirements, "test_days_min"),
        (prereg.data_requirements, "eligible_locations_min"),
        (prereg.data_requirements, "events_above_100_min_at_3h"),
        (prereg.thresholds.location_win_fraction_min, "numerator"),
    ):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(obj, field, 0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        delattr(prereg.thresholds, "invalid_forecasts_max")
    # The failed mutations left the gate behaviour unchanged.
    assert evaluate_gate(make(), prereg).outcome is Outcome.PASS
    assert evaluate_gate(make(invalid_forecasts=1), prereg).outcome is Outcome.FAIL


@pytest.mark.parametrize("field", [
    "ci_lower_bound_min", "not_worse_than_climatology",
    "recall_above_100_max_drop_pp", "location_win_fraction_min",
    "invalid_forecasts_max", "relative_mae_reduction_min",
])
def test_missing_threshold_raises(prereg, field):
    th = dataclasses.replace(prereg.thresholds, **{field: None})
    broken = dataclasses.replace(prereg, thresholds=th)
    with pytest.raises(PreregistrationError):
        evaluate_gate(make(), broken)


@pytest.mark.parametrize("field", [
    "test_days_min", "eligible_locations_min", "events_above_100_min_at_3h",
])
def test_missing_data_requirement_raises(prereg, field):
    dr = dataclasses.replace(prereg.data_requirements, **{field: None})
    broken = dataclasses.replace(prereg, data_requirements=dr)
    with pytest.raises(PreregistrationError):
        evaluate_gate(make(), broken)


def test_missing_per_horizon_reduction_threshold_raises(prereg):
    rel = {1: 0.05, 3: 0.10}
    th = dataclasses.replace(prereg.thresholds, relative_mae_reduction_min=rel)
    with pytest.raises(PreregistrationError):
        evaluate_gate(make(), dataclasses.replace(prereg, thresholds=th))


def test_no_preregistration_raises():
    with pytest.raises(PreregistrationError):
        evaluate_gate(make(), None)


def test_changed_threshold_applies_only_from_loaded_file(tmp_path):
    # Metrics sit exactly on the approved thresholds' near side: 3h reduction 0.12.
    metrics = make()
    approved = load(tmp_path, prereg_dict(), "approved.json")
    assert evaluate_gate(metrics, approved).outcome is Outcome.PASS

    changed = prereg_dict()
    changed["thresholds"]["relative_mae_reduction_min"]["3"] = 0.13
    changed_prereg = load(tmp_path, changed, "changed.json")
    res = evaluate_gate(metrics, changed_prereg)
    assert res.outcome is Outcome.FAIL
    assert names_failed(res.rule_checks) == {"relative_mae_reduction_vs_persistence"}
    # The approved object is untouched and still passes.
    assert evaluate_gate(metrics, approved).outcome is Outcome.PASS

    # Each other changed value is honoured and no hidden default is used.
    for path, value, expect_data, expect_rule in (
        (("data_requirements", "test_days_min"), 91, {"test_period_days"}, set()),
        (("data_requirements", "eligible_locations_min"), 6, {"eligible_locations"}, set()),
        (("data_requirements", "events_above_100_min_at_3h"), 51, {"events_above_100_at_3h"}, set()),
        (("thresholds", "ci_lower_bound_min"), 0.02, set(), {"ci_lower_bound"}),
        (("thresholds", "recall_above_100_max_drop_pp"), 0.5, set(), {"recall_above_100_at_3h"}),
        (("thresholds", "location_win_fraction_min"), {"numerator": 1, "denominator": 1}, set(), {"location_wins"}),
    ):
        raw = copy.deepcopy(prereg_dict())
        raw[path[0]][path[1]] = value
        res = evaluate_gate(metrics, load(tmp_path, raw, f"c_{path[1]}.json"))
        assert names_failed(res.data_checks) == expect_data, path
        assert names_failed(res.rule_checks) == expect_rule, path
        expected = Outcome.INCONCLUSIVE if expect_data else Outcome.FAIL
        assert res.outcome is expected, path

    relaxed = prereg_dict()
    relaxed["thresholds"]["invalid_forecasts_max"] = 2
    res = evaluate_gate(make(invalid_forecasts=2), load(tmp_path, relaxed, "relaxed.json"))
    assert res.outcome is Outcome.PASS
    assert math.isclose(0.12, metrics.relative_mae_reduction[3])
