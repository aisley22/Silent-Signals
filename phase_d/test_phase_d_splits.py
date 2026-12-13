"""Tests for phase_d.splits: split validation, leakage, origins, eligibility, sealing.

All expected numbers are counted by hand from the fixtures built here.
No network access.
"""

import datetime as dt

import numpy as np
import pytest

from phase_d.dataset import HourlySeries
from phase_d.errors import SealedAccessError, SplitError
from phase_d.phase_d_support import hourly_grid
from phase_d.splits import (
    OriginAccounting,
    Period,
    SealedPeriods,
    SplitSpec,
    TestStageToken,
    assert_no_leakage,
    build_common_origins,
    eligible_locations,
    issue_test_stage_token,
    validate_split,
)

HORIZONS = (3,)


def make_spec(train=("2024-01-01T00:00", "2024-01-03T00:00"),
              validation=("2024-01-04T00:00", "2024-01-05T00:00"),
              test=("2024-01-06T00:00", "2024-01-07T00:00"),
              embargo=24):
    return SplitSpec(
        Period.from_iso(*train), Period.from_iso(*validation), Period.from_iso(*test), embargo
    )


# ---------------------------------------------------------------- validate_split


def test_valid_split_passes_with_gap_exactly_equal_to_embargo():
    # train ends Jan 3 00:00, validation starts Jan 4 00:00: gap is exactly 24 h.
    validate_split(make_spec(), HORIZONS)


def test_empty_period_error_names_the_period():
    spec = make_spec(validation=("2024-01-05T00:00", "2024-01-04T00:00"))
    with pytest.raises(SplitError, match="validation period is empty"):
        validate_split(spec, HORIZONS)


def test_empty_period_without_whole_hour_names_the_period():
    spec = make_spec(test=("2024-01-06T00:10", "2024-01-06T00:50"))
    with pytest.raises(SplitError, match="test period is empty"):
        validate_split(spec, HORIZONS)


def test_overlapping_periods_error():
    spec = make_spec(validation=("2024-01-02T00:00", "2024-01-05T00:00"))
    with pytest.raises(SplitError, match="train and validation periods overlap"):
        validate_split(spec, HORIZONS)


def test_gap_smaller_than_embargo_error():
    # train ends Jan 3 00:00; validation starts Jan 3 12:00: gap 12 h < 24 h.
    spec = make_spec(validation=("2024-01-03T12:00", "2024-01-05T00:00"))
    with pytest.raises(SplitError, match=r"gap between train and validation.*12 hours"):
        validate_split(spec, HORIZONS)


def test_gap_one_hour_short_of_embargo_is_rejected():
    spec = make_spec(test=("2024-01-05T23:00", "2024-01-07T00:00"))
    with pytest.raises(SplitError, match=r"gap between validation and test.*23 hours"):
        validate_split(spec, HORIZONS)


def test_embargo_below_largest_horizon_rejected():
    spec = make_spec(embargo=24)
    with pytest.raises(SplitError, match="embargo_hours 24 is below the required 48"):
        validate_split(spec, (3, 48))


# ---------------------------------------------------------------- leakage

# test start Jan 6 00:00 minus 24 h embargo => limit Jan 5 00:00.
TEST_START = "2024-01-06T00:00"


def _clean_train():
    return ["2024-01-01T00:00", "2024-01-02T00:00"]


def test_no_leakage_passes_when_all_targets_before_limit():
    # Last record Jan 4 20:00 + 3 h = Jan 4 23:00 < Jan 5 00:00.
    assert_no_leakage(
        _clean_train(), ["2024-01-04T00:00", "2024-01-04T20:00"], TEST_START, 24, HORIZONS
    )


def test_leakage_by_timestamp_names_the_record():
    validation = ["2024-01-04T00:00", "2024-01-05T00:00"]  # record 1 == limit
    with pytest.raises(SplitError) as info:
        assert_no_leakage(_clean_train(), validation, TEST_START, 24, HORIZONS)
    message = str(info.value)
    assert "validation record 1 at 2024-01-05T00" in message
    assert "target hour" not in message


def test_leakage_by_timestamp_in_train_names_train():
    with pytest.raises(SplitError, match="train record 2 at 2024-01-05T06"):
        assert_no_leakage(
            _clean_train() + ["2024-01-05T06:00"], [], TEST_START, 24, HORIZONS
        )


def test_leakage_by_horizon_target_names_record_and_horizon():
    # Jan 4 21:00 + 3 h = Jan 5 00:00 == limit: the timestamp is earlier, the target is not.
    validation = ["2024-01-04T00:00", "2024-01-04T21:00"]
    with pytest.raises(SplitError) as info:
        assert_no_leakage(_clean_train(), validation, TEST_START, 24, HORIZONS)
    message = str(info.value)
    assert "validation record 1 at 2024-01-04T21" in message
    assert "target hour 2024-01-05T00" in message
    assert "horizon 3" in message


def test_leakage_uses_every_horizon():
    # Jan 4 00:00 + 24 h = Jan 5 00:00: only the longer horizon leaks.
    with pytest.raises(SplitError, match="horizon 24"):
        assert_no_leakage(_clean_train(), ["2024-01-04T00:00"], TEST_START, 24, (3, 24))


# ---------------------------------------------------------------- origin accounting


def _series(location, n, aqi_nan=(), pm_nan=(), truth_nan=()):
    grid = hourly_grid(n)  # 2024-01-01T00 onward
    aqi = np.full(n, 50.0)
    pm = np.full(n, 10.0)
    for i in aqi_nan:
        aqi[i] = np.nan
    for i in pm_nan:
        pm[i] = np.nan
    truth = np.full(n, 50.0)
    for i in truth_nan:
        truth[i] = np.nan
    series = HourlySeries(location_id=location, times=grid, values={"us_aqi": aqi, "pm2_5": pm})
    return series, truth


FULL_PERIOD = Period.from_iso("2024-01-01T00:00", "2024-01-03T23:00")  # hours 0..71


def test_possible_final_and_reasons_hand_counted_three_locations():
    # 72 hours, horizon 3 => origins t = 0..68, possible = 72 - 3 = 69 for each location.
    fixtures = {
        # loc_0: nothing missing.
        "loc_0": _series("loc_0", 72),
        # loc_1:
        #  us_aqi NaN at hours 5, 10                       -> origin_aqi_missing: origins 5, 10 (2)
        #  truth NaN at hour 8 (origin 5, already claimed), 30 (origin 27), 71 (origin 68)
        #                                                  -> ground_truth_missing: 27, 68 (2)
        #  pm2_5 NaN at hours 5 (claimed), 20, 27 (claimed), 70 (outside possible origins)
        #                                                  -> feature_missing:pm2_5: origin 20 (1)
        # excluded 5, final 64.
        "loc_1": _series(
            "loc_1", 72, aqi_nan=(5, 10), pm_nan=(5, 20, 27, 70), truth_nan=(8, 30, 71)
        ),
        # loc_2: us_aqi NaN at hours 0,1,2 and at 70,71 (the last two are not origins).
        #  -> origin_aqi_missing: 3, final 66.
        "loc_2": _series("loc_2", 72, aqi_nan=(0, 1, 2, 70, 71)),
    }
    results = {
        loc: build_common_origins(s, truth, FULL_PERIOD, 3, ("us_aqi", "pm2_5"))
        for loc, (s, truth) in fixtures.items()
    }

    a0, a1, a2 = results["loc_0"], results["loc_1"], results["loc_2"]
    assert (a0.possible, a0.final, a0.excluded_by_reason) == (69, 69, {})

    assert a1.possible == 69
    assert a1.final == 64
    assert a1.excluded_by_reason == {
        "origin_aqi_missing": 2,
        "ground_truth_missing": 2,
        "feature_missing:pm2_5": 1,
    }
    expected_excluded = {5, 10, 27, 68, 20}
    base = np.datetime64("2024-01-01T00", "h")
    kept = {int((t - base) / np.timedelta64(1, "h")) for t in a1.origins}
    assert kept == set(range(69)) - expected_excluded

    assert (a2.possible, a2.final) == (69, 66)
    assert a2.excluded_by_reason == {"origin_aqi_missing": 3}
    assert len(a2.origins) == 66


def test_possible_counts_origins_even_when_data_absent():
    series, truth = _series("loc", 72, aqi_nan=tuple(range(72)))
    acc = build_common_origins(series, truth, FULL_PERIOD, 3, ("us_aqi",))
    assert acc.possible == 69 and acc.final == 0
    assert acc.excluded_by_reason == {"origin_aqi_missing": 69}


def test_sub_period_possible_is_length_minus_horizon():
    # Hours 10..33 inclusive = 24 hours; horizon 6 => possible = 18.
    series, truth = _series("loc", 72)
    period = Period.from_iso("2024-01-01T10:00", "2024-01-02T09:00")
    acc = build_common_origins(series, truth, period, 6, ("us_aqi",))
    assert acc.possible == 18 and acc.final == 18


def test_lag_before_period_start_is_used_when_available_else_excluded():
    # Lags (0, 2): the period starts at hour 0 so origins 0 and 1 lack t-2.
    series, truth = _series("loc", 72)
    acc = build_common_origins(
        series, truth, FULL_PERIOD, 3, ("us_aqi",), us_aqi_lags_hours=(0, 2)
    )
    assert acc.possible == 69
    assert acc.excluded_by_reason == {"feature_missing:us_aqi": 2}
    assert acc.final == 67

    # Period starting at hour 24 can read lag hours 22, 23 from before the period.
    period = Period.from_iso("2024-01-02T00:00", "2024-01-03T23:00")  # 48 h, possible 45
    acc2 = build_common_origins(
        series, truth, period, 3, ("us_aqi",), us_aqi_lags_hours=(0, 2)
    )
    assert acc2.possible == 45 and acc2.final == 45


# ---------------------------------------------------------------- eligibility


def _acc_with_days(n_days, per_day=2, offset_hours=12):
    """OriginAccounting with `per_day` origins on each of `n_days` consecutive UTC days."""
    day0 = np.datetime64("2024-01-01T00", "h")
    origins = np.array(
        [
            day0 + np.timedelta64(24 * d + offset_hours + k, "h")
            for d in range(n_days)
            for k in range(per_day)
        ],
        dtype="datetime64[h]",
    )
    return OriginAccounting(
        possible=len(origins), final=len(origins), excluded_by_reason={}, origins=origins
    )


def test_89_days_not_eligible_90_days_eligible():
    accounting = {
        "loc_89": _acc_with_days(89),
        "loc_90": _acc_with_days(90),
        "loc_100": _acc_with_days(100, per_day=1),
        "loc_1": _acc_with_days(1, per_day=20),  # many origins, one day
    }
    assert eligible_locations(accounting) == ("loc_100", "loc_90")


def test_eligibility_counts_distinct_days_not_origins():
    # 89 days with 24 origins each (2136 origins) is still 89 days.
    assert eligible_locations({"a": _acc_with_days(89, per_day=24, offset_hours=0)}) == ()


def test_eligibility_days_are_utc_calendar_days():
    # 23:00 on Jan 1 and 00:00 on Jan 2 are adjacent hours but two UTC days.
    origins = np.array(["2024-01-01T23", "2024-01-02T00"], dtype="datetime64[h]")
    acc = OriginAccounting(2, 2, {}, origins)
    assert eligible_locations({"x": acc}, min_days=2) == ("x",)
    # 00:00 and 23:00 on the same day are one day.
    same = np.array(["2024-01-02T00", "2024-01-02T23"], dtype="datetime64[h]")
    acc_same = OriginAccounting(2, 2, {}, same)
    assert eligible_locations({"y": acc_same}, min_days=2) == ()


def test_eligibility_depends_only_on_accounting_and_is_repeatable():
    accounting = {"b": _acc_with_days(90), "a": _acc_with_days(90), "c": _acc_with_days(10)}
    first = eligible_locations(accounting)
    # Whatever a caller later does with invalid forecasts, the inputs are unchanged.
    second = eligible_locations(accounting)
    assert first == second == ("a", "b")
    assert isinstance(first, tuple)


# ---------------------------------------------------------------- sealed accessor


def _sealed():
    n = 240  # 10 days from 2024-01-01T00; value == hour index
    grid = hourly_grid(n)
    series = {
        loc: HourlySeries(
            location_id=loc, times=grid, values={"us_aqi": np.arange(n, dtype=float) + shift}
        )
        for loc, shift in (("loc_a", 0.0), ("loc_b", 1000.0))
    }
    return SealedPeriods(series, make_spec()), grid


def test_train_and_validation_return_only_inclusive_period_data():
    sealed, grid = _sealed()
    train = sealed.train()
    # Train: Jan 1 00:00 .. Jan 3 00:00 inclusive = hours 0..48 (49 rows).
    a = train["loc_a"]
    assert len(a.times) == 49
    assert a.times[0] == grid[0] and a.times[-1] == grid[48]
    assert a.values["us_aqi"][0] == 0.0 and a.values["us_aqi"][-1] == 48.0
    assert train["loc_b"].values["us_aqi"][-1] == 1048.0

    val = sealed.validation()["loc_a"]
    # Validation: Jan 4 00:00 .. Jan 5 00:00 = hours 72..96 (25 rows).
    assert len(val.times) == 25
    assert val.times[0] == grid[72] and val.times[-1] == grid[96]
    assert val.values["us_aqi"][0] == 72.0 and val.values["us_aqi"][-1] == 96.0


def test_test_without_token_raises_immediately():
    sealed, _ = _sealed()
    with pytest.raises(SealedAccessError):
        sealed.test(None)
    with pytest.raises(SealedAccessError):
        sealed.test(object())
    with pytest.raises(SealedAccessError):
        sealed.test("token")


def test_test_without_argument_is_a_type_error_not_data():
    sealed, _ = _sealed()
    with pytest.raises(TypeError):
        sealed.test()


def test_test_with_issued_token_returns_test_period_data():
    sealed, grid = _sealed()
    test = sealed.test(issue_test_stage_token())
    # Test: Jan 6 00:00 .. Jan 7 00:00 = hours 120..144 (25 rows).
    a = test["loc_a"]
    assert len(a.times) == 25
    assert a.times[0] == grid[120] and a.times[-1] == grid[144]
    assert a.values["us_aqi"][0] == 120.0 and a.values["us_aqi"][-1] == 144.0


def test_directly_constructing_token_raises_sealed_access_error():
    with pytest.raises(SealedAccessError):
        TestStageToken()
    with pytest.raises(SealedAccessError):
        TestStageToken(object())


def test_accessor_exposes_no_full_series():
    sealed, _ = _sealed()
    public = {name for name in dir(sealed) if not name.startswith("_")}
    assert public == {"train", "validation", "test"}
    for name in ("series", "data", "full", "all", "values", "times"):
        assert not hasattr(sealed, name)
    assert "<sealed>" in repr(sealed)


def test_returned_slices_are_copies():
    sealed, _ = _sealed()
    first = sealed.train()
    first["loc_a"].values["us_aqi"][:] = -1.0
    assert sealed.train()["loc_a"].values["us_aqi"][0] == 0.0
