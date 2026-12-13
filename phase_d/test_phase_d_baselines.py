"""Hand-computed tests for phase_d.baselines (Requirements 7.1-7.3, 13.3, 15.3)."""
from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from app.classifier import classify_aqi
from phase_d.baselines import (
    fit_climatology,
    persistence,
    rules_reference,
    rules_reference_categories,
)
from phase_d.dataset import HourlySeries
from phase_d.errors import BaselineError, SealedAccessError
from phase_d.splits import Period, SealedPeriods, SplitSpec


def _h(text: str) -> np.datetime64:
    return np.datetime64(text, "h")


def _hours(start: str, n: int) -> np.ndarray:
    return _h(start) + np.arange(n) * np.timedelta64(1, "h")


# ---------------------------------------------------------------- persistence
def test_persistence_equals_origin_value_and_nan_when_absent():
    times = _hours("2024-01-01T00", 48)
    series = HourlySeries("A", times, {"us_aqi": np.arange(48, dtype=float)})
    origins = np.array(
        [_h("2024-01-01T05"), _h("2024-01-02T10"), _h("2024-01-05T00")],
        dtype="datetime64[h]",
    )
    for horizon in (1, 3, 24):
        out = persistence(series, origins, horizon)
        assert out[0] == 5.0
        assert out[1] == 34.0
        assert np.isnan(out[2])


def test_persistence_nan_origin_value_stays_nan():
    times = _hours("2024-01-01T00", 3)
    series = HourlySeries("A", times, {"us_aqi": np.array([10.0, np.nan, 30.0])})
    out = persistence(series, times, 3)
    assert out[0] == 10.0 and np.isnan(out[1]) and out[2] == 30.0


# ---------------------------------------------------------------- climatology
def _train_truth():
    # day d (1..3), hour h -> 10*d + h ; hour mean = 20 + h
    times = _hours("2024-01-01T00", 72)
    truth = np.array([10.0 * (i // 24 + 1) + i % 24 for i in range(72)])
    return times, truth


def test_climatology_means_per_hour_of_day():
    table = fit_climatology({"A": _train_truth()})
    assert np.array_equal(table.means["A"], 20.0 + np.arange(24))


def test_climatology_predicts_target_hour_of_day():
    table = fit_climatology({"A": _train_truth()})
    origins = np.array([_h("2024-02-10T05"), _h("2024-02-10T22")], dtype="datetime64[h]")
    # 05 + 3h -> hour 8 -> 28 ; 22 + 3h -> 01:00 next day -> hour 1 -> 21
    assert list(table.predict("A", origins, 3)) == [28.0, 21.0]
    # horizon 24 keeps hour of day: 05 -> 25
    assert list(table.predict("A", origins, 24)) == [25.0, 42.0]


def test_climatology_ignores_nan_truth_and_per_location():
    times = _hours("2024-01-01T00", 48)
    truth = np.array([float(i % 24) for i in range(48)])
    truth[24 + 7] = np.nan  # hour 7 only has day-1 value 7
    truth[3] = 100.0  # hour 3: (100 + 3) / 2
    table = fit_climatology({"A": (times, truth), "B": (times, truth + 1000)})
    assert table.means["A"][7] == 7.0
    assert table.means["A"][3] == 51.5
    assert table.means["B"][7] == 1007.0
    out = table.predict("B", np.array([_h("2024-03-01T00")], dtype="datetime64[h]"), 7)
    assert out[0] == 1007.0


def test_climatology_missing_hour_error_names_location_and_hour():
    times = _hours("2024-01-01T00", 12)  # hours 0..11 only
    table = fit_climatology({"Loc1": (times, np.arange(12, dtype=float))})
    origins = np.array([_h("2024-02-01T09")], dtype="datetime64[h]")
    with pytest.raises(BaselineError) as exc:
        table.predict("Loc1", origins, 3)  # target hour 12
    assert "Loc1" in str(exc.value) and "12" in str(exc.value)


def test_climatology_unknown_location_raises():
    table = fit_climatology({"A": _train_truth()})
    with pytest.raises(BaselineError):
        table.predict("Z", np.array([_h("2024-02-01T00")], dtype="datetime64[h]"), 3)


# ------------------------------------------------- train-only / sealed periods
def _sealed(later_offset: float):
    times = _hours("2024-01-01T00", 9 * 24)  # 2024-01-01 .. 2024-01-09 23:00
    aqi = np.array([10.0 * (i // 24 + 1) + i % 24 for i in range(len(times))])
    in_later = times >= _h("2024-01-05T00")
    aqi = aqi + np.where(in_later, later_offset, 0.0)
    series = HourlySeries("A", times, {"us_aqi": aqi})
    spec = SplitSpec(
        train=Period(dt.datetime(2024, 1, 1), dt.datetime(2024, 1, 3, 23)),
        validation=Period(dt.datetime(2024, 1, 5), dt.datetime(2024, 1, 6, 23)),
        test=Period(dt.datetime(2024, 1, 8), dt.datetime(2024, 1, 9, 23)),
        embargo_hours=24,
    )
    return SealedPeriods({"A": series}, spec)


def _fit_from_train(sealed: SealedPeriods):
    return fit_climatology(
        {loc: (s.times, s.values["us_aqi"]) for loc, s in sealed.train().items()}
    )


def test_climatology_unchanged_when_validation_or_test_values_change():
    base = _fit_from_train(_sealed(0.0))
    changed = _fit_from_train(_sealed(9999.0))
    assert np.array_equal(base.means["A"], 20.0 + np.arange(24))
    assert np.array_equal(base.means["A"], changed.means["A"])


def test_train_slice_contains_only_train_period_and_test_needs_token():
    sealed = _sealed(0.0)
    train = sealed.train()["A"]
    assert len(train.times) == 72
    assert train.times.max() == _h("2024-01-03T23")
    with pytest.raises(SealedAccessError):
        sealed.test(None)
    with pytest.raises(SealedAccessError):
        sealed.test(object())


# ------------------------------------------------------------ rules reference
@pytest.mark.parametrize(
    "value",
    [0, 50, 51, 100, 101, 150, 151, 200, 201, 300, 301, 500, 0.0, 50.5, 500.0],
)
def test_rules_reference_equals_classify_aqi_at_boundaries(value):
    assert rules_reference(value) == classify_aqi(value)


def test_rules_reference_none_and_nan_are_unknown():
    assert rules_reference(None) == classify_aqi(None) == "Unknown"
    assert rules_reference(float("nan")) == classify_aqi(float("nan")) == "Unknown"


def test_rules_reference_categories_maps_each_value():
    values = [0, 50, 51, 100, 101, 150, 151, 200, 201, 300, 301, 500, np.nan]
    expected = [classify_aqi(None if np.isnan(v) else float(v)) for v in values]
    assert rules_reference_categories(values) == expected
    assert expected[-1] == "Unknown"
