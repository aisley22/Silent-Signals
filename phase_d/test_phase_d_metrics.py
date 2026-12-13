"""Hand-computed tests for phase_d.metrics (Requirements 8.1-8.5, 8.7, 15.3)."""

from __future__ import annotations

import math

import pytest

from phase_d.metrics import (
    category_accuracy,
    count_events_above_100,
    count_location_wins,
    evaluate_method,
    location_table,
    location_win,
    mae,
    pool,
    pooled_relative_mae_reduction,
    recall_above_100,
    relative_mae_reduction,
    rmse,
)

# Vector A spans Good, Moderate, USG, Unhealthy and the 100 boundary.
# errors 10, 10, 19, 60 -> abs sum 99, squared sum 100+100+361+3600 = 4161.
A_TRUE = [30.0, 100.0, 101.0, 160.0]
A_PRED = [40.0, 90.0, 120.0, 100.0]

# Vector B: errors 10, 10 -> abs sum 20, squared sum 200.
B_TRUE = [50.0, 200.0]
B_PRED = [60.0, 190.0]


def test_mae_and_rmse_hand_computed():
    assert mae(A_TRUE, A_PRED) == pytest.approx(99 / 4)  # 24.75
    assert rmse(A_TRUE, A_PRED) == pytest.approx(math.sqrt(4161 / 4))
    assert rmse([0.0, 0.0], [3.0, 4.0]) == pytest.approx(math.sqrt(12.5))


def test_category_accuracy_uses_classify_aqi_on_both_sides():
    # Good/Good ok, Moderate/Moderate ok, USG/USG ok, Unhealthy/Moderate wrong.
    assert category_accuracy(A_TRUE, A_PRED) == pytest.approx(0.75)
    # 100 is Moderate and 101 is USG: crossing the boundary is a miss.
    assert category_accuracy([100.0], [101.0]) == 0.0
    assert category_accuracy([50.0], [50.0]) == 1.0
    assert category_accuracy([50.0], [51.0]) == 0.0


def test_events_and_recall_boundary():
    # Events are 101 and 160 only; exactly 100 is not an event.
    assert count_events_above_100(A_TRUE) == 2
    assert count_events_above_100([100.0]) == 0
    assert count_events_above_100([101.0]) == 1
    # 101 -> 120 is a hit, 160 -> 100 is a miss (100 is not positive).
    assert recall_above_100(A_TRUE, A_PRED) == pytest.approx(0.5)
    assert recall_above_100([101.0], [101.0]) == 1.0
    assert recall_above_100([101.0], [100.0]) == 0.0


def test_no_event_case_recall_is_none():
    t, p = [10.0, 100.0], [200.0, 100.0]
    assert recall_above_100(t, p) is None
    m = evaluate_method(t, p)
    assert m.recall_above_100 is None
    assert m.events_above_100 == 0
    assert m.mae == pytest.approx(95.0)  # errors 190 and 0


def test_evaluate_method_valid_forecast():
    m = evaluate_method(A_TRUE, A_PRED)
    assert m.available and m.invalid_count == 0
    assert m.n_origins == 4
    assert m.mae == pytest.approx(24.75)
    assert m.rmse == pytest.approx(math.sqrt(4161 / 4))
    assert m.category_accuracy == pytest.approx(0.75)
    assert m.recall_above_100 == pytest.approx(0.5)
    assert m.events_above_100 == 2
    assert m.diagnostic is None
    assert m.values.abs_error_sum == pytest.approx(99.0)
    assert m.values.sq_error_sum == pytest.approx(4161.0)


def test_invalid_forecast_makes_primary_none_and_fills_diagnostic():
    t = [30.0, 101.0, 160.0]
    p = [40.0, float("nan"), 120.0]
    m = evaluate_method(t, p)
    assert not m.available
    assert m.invalid_count == 1
    assert m.mae is None and m.rmse is None
    assert m.category_accuracy is None and m.recall_above_100 is None
    assert m.values is None
    # Full set still counted.
    assert m.n_origins == 3
    assert m.events_above_100 == 2
    # Diagnostic over origins 0 and 2 only: errors 10 and 40.
    d = m.diagnostic
    assert d is not None and d.diagnostic is True
    assert d.n_origins == 2
    assert d.mae == pytest.approx(25.0)
    assert d.rmse == pytest.approx(math.sqrt(850.0))
    assert d.category_accuracy == pytest.approx(0.5)  # Good ok, Unhealthy vs USG wrong
    assert d.events_above_100 == 1
    assert d.recall_above_100 == pytest.approx(1.0)


def test_metric_functions_do_not_hide_nan():
    assert math.isnan(mae([1.0], [float("nan")]))
    with pytest.raises(ValueError):
        category_accuracy([1.0], [float("nan")])
    with pytest.raises(ValueError):
        recall_above_100([1.0], [float("nan")])


def test_per_location_versus_pooled_is_origin_weighted():
    a, b = evaluate_method(A_TRUE, A_PRED), evaluate_method(B_TRUE, B_PRED)
    assert a.mae == pytest.approx(24.75)
    assert b.mae == pytest.approx(10.0)
    pooled = pool({"A": a, "B": b}, ["A", "B"])
    assert pooled.locations == ("A", "B")
    assert pooled.n_origins == 6
    assert pooled.mae == pytest.approx(119 / 6)  # 19.8333..., not (24.75+10)/2
    assert pooled.mae != pytest.approx((24.75 + 10.0) / 2)
    assert pooled.rmse == pytest.approx(math.sqrt(4361 / 6))
    # Correct categories: A 3 of 4, B 1 of 2 (50 vs 60 wrong, 200 vs 190 ok).
    assert pooled.category_accuracy == pytest.approx(4 / 6)
    # Events: A 2 (1 hit), B 1 (1 hit).
    assert pooled.events_above_100 == 3
    assert pooled.recall_above_100 == pytest.approx(2 / 3)
    assert pooled.available and pooled.diagnostic is None


def test_pooled_ignores_ineligible_location():
    a, b = evaluate_method(A_TRUE, A_PRED), evaluate_method(B_TRUE, B_PRED)
    c1 = evaluate_method([10.0, 20.0, 300.0], [10.0, 20.0, 300.0])
    c2 = evaluate_method([10.0, 20.0, 300.0], [500.0, float("nan"), 0.0])
    p1 = pool({"A": a, "B": b, "C": c1}, ["A", "B"])
    p2 = pool({"A": a, "B": b, "C": c2}, ["A", "B"])
    assert p1 == p2
    assert p1.n_origins == 6 and p1.invalid_count == 0
    assert p1.mae == pytest.approx(119 / 6)


def test_pool_with_invalid_forecast_is_unavailable_with_diagnostic():
    a = evaluate_method(A_TRUE, A_PRED)
    bad = evaluate_method([30.0, 101.0, 160.0], [40.0, float("nan"), 120.0])
    pooled = pool({"A": a, "X": bad}, ["A", "X"])
    assert not pooled.available and pooled.invalid_count == 1
    assert pooled.mae is None and pooled.rmse is None
    assert pooled.category_accuracy is None and pooled.recall_above_100 is None
    assert pooled.n_origins == 7
    assert pooled.events_above_100 == 4
    d = pooled.diagnostic
    assert d.diagnostic is True and d.n_origins == 6
    assert d.mae == pytest.approx((99 + 50) / 6)


def test_pool_missing_location_raises():
    with pytest.raises(KeyError):
        pool({"A": evaluate_method(A_TRUE, A_PRED)}, ["A", "Z"])


def test_relative_mae_reduction_including_zero_baseline():
    assert relative_mae_reduction(8.0, 10.0) == pytest.approx(0.2)
    assert relative_mae_reduction(12.0, 10.0) == pytest.approx(-0.2)
    assert relative_mae_reduction(0.0, 0.0) == 0.0
    assert relative_mae_reduction(5.0, 0.0) == float("-inf")


def test_location_win_is_strict():
    assert location_win(4.0, 5.0) is True
    assert location_win(5.0, 5.0) is False  # equal MAE is not a win
    assert location_win(6.0, 5.0) is False
    assert location_win(None, 5.0) is False
    assert location_win(4.0, None) is False


def _pair(true, pers, cand):
    return evaluate_method(true, pers), evaluate_method(true, cand)


def test_location_table_and_win_counts_eligible_only():
    t = [10.0, 20.0]
    per_location = {
        # persistence MAE 10, candidate MAE 5 -> win, reduction 0.5
        "L1": _pair(t, [20.0, 30.0], [15.0, 25.0]),
        # equal MAE 10 -> not a win, reduction 0.0
        "L2": _pair(t, [20.0, 30.0], [0.0, 10.0]),
        # ineligible, candidate better -> row still listed with win True
        "L3": _pair(t, [20.0, 30.0], [10.0, 20.0]),
        # candidate invalid -> MAE None, no win, no reduction
        "L4": _pair(t, [20.0, 30.0], [float("nan"), 20.0]),
    }
    rows = location_table(per_location, ["L1", "L2", "L4"])
    assert [r.location for r in rows] == ["L1", "L2", "L3", "L4"]
    assert [r.eligible for r in rows] == [True, True, False, True]
    r1, r2, r3, r4 = rows
    assert r1.persistence_mae_3h == pytest.approx(10.0)
    assert r1.candidate_mae_3h == pytest.approx(5.0)
    assert r1.relative_reduction == pytest.approx(0.5) and r1.location_win
    assert r2.relative_reduction == pytest.approx(0.0) and not r2.location_win
    assert r3.location_win and not r3.eligible
    assert r4.candidate_mae_3h is None and r4.relative_reduction is None
    assert not r4.location_win and r4.candidate_invalid_count == 1
    # Only eligible locations count: L1 wins, L3 is ignored.
    assert count_location_wins(rows, ["L1", "L2", "L4"]) == 1
    assert count_location_wins(rows, ["L1", "L2", "L3", "L4"]) == 2


def test_pooled_relative_mae_reduction():
    a, b = evaluate_method(A_TRUE, A_PRED), evaluate_method(B_TRUE, B_PRED)
    cand = pool({"A": a, "B": b}, ["A", "B"])  # MAE 119/6
    base = pool({"A": evaluate_method(A_TRUE, [x + 20 for x in A_TRUE]),
                 "B": evaluate_method(B_TRUE, [x + 20 for x in B_TRUE])}, ["A", "B"])
    assert base.mae == pytest.approx(20.0)
    assert pooled_relative_mae_reduction(cand, base) == pytest.approx(1 - (119 / 6) / 20)
    bad = pool({"X": evaluate_method([1.0], [float("nan")])}, ["X"])
    assert pooled_relative_mae_reduction(bad, base) is None
