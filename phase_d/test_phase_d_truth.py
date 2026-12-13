"""Tests for phase_d.truth using the TEST-ONLY table (not an EPA table).

Expected values are hand-computed from TEST_TABLE:
  pm25: (0,10)->0..50, (10.1,20)->51..100, (20.1,40)->101..200, 1 decimal
  o3:   (0,50)->0..50, (51,100)->51..100, (101,200)->101..200, 0 decimals
  I = (Ihi-Ilo)/(BPhi-BPlo)*(C-BPlo)+Ilo, truncate, then round half up.
"""
import numpy as np
import pytest

from phase_d.aqi_tables import TEST_TABLE
from phase_d.dataset import HourlySeries
from phase_d.truth import TruthMethod, cross_check, ground_truth_aqi

NAN = float("nan")


def make_series(**cols):
    n = len(next(iter(cols.values())))
    times = np.datetime64("2024-01-01T00", "h") + np.arange(n)
    return HourlySeries(
        location_id="loc",
        times=times,
        values={k: np.array(v, dtype=float) for k, v in cols.items()},
    )


def computed(pm_avg=1, pm_min=1, o3_avg=1, o3_min=1):
    return TruthMethod(
        "computed",
        table=TEST_TABLE,
        averaging_hours={"pm25": pm_avg, "o3": o3_avg},
        min_valid_hours={"pm25": pm_min, "o3": o3_min},
    )


def run(method, **cols):
    return ground_truth_aqi(make_series(**cols), method)


def assert_same(actual, expected):
    np.testing.assert_array_equal(np.asarray(actual), np.asarray(expected, dtype=float))


# ---- sub-indices at and around breakpoints -------------------------------

def test_pm25_breakpoint_edges():
    # 0->0, 10.0->50, 10.1->51, 20.0->100, 20.1->101, 40.0->200
    out = run(computed(), pm25=[0.0, 10.0, 10.1, 20.0, 20.1, 40.0])
    assert_same(out, [0, 50, 51, 100, 101, 200])


def test_pm25_interior_values():
    # 5.0 -> 25 ; 15.0 -> 49/9.9*4.9+51 = 75.25 -> 75 ; 30.0 -> 99/19.9*9.9+101 = 150.25 -> 150
    out = run(computed(), pm25=[5.0, 15.0, 30.0])
    assert_same(out, [25, 75, 150])


def test_pm25_truncation_closes_gap_between_bands():
    # 10.05 and 10.09 truncate to 10.0 -> 50 (not in the 10.0..10.1 gap)
    out = run(computed(), pm25=[10.05, 10.09, 40.05])
    assert_same(out, [50, 50, 200])


def test_pm25_above_top_band_is_nan():
    out = run(computed(), pm25=[40.1, 100.0])
    assert np.isnan(out).all()


def test_o3_edges_and_truncation():
    # o3 truncates to integers: 50.9 -> 50 -> 50 ; 75.5 -> 75 -> 49/49*24+51 = 75
    out = run(computed(), o3=[0.0, 50.0, 50.9, 51.0, 75.5, 100.0, 101.0, 200.0, 201.0])
    assert_same(out, [0, 50, 50, 51, 75, 100, 101, 200, NAN])


def test_round_half_up():
    # pm25 0.1 -> 5*0.1 = 0.5 -> 1 ; 0.5 -> 5*0.5 = 2.5 -> 3 ; 0.4 -> 2.0 -> 2
    out = run(computed(), pm25=[0.1, 0.5, 0.4])
    assert_same(out, [1, 3, 2])


# ---- rolling windows ------------------------------------------------------

def test_rolling_mean_uses_preceding_hours_and_start_window():
    # window 3, min 2. t0: 1 valid -> NaN. t1: mean(10,20)=15 -> 75.
    # t2: mean(10,20,30)=20 -> 100. t3: mean(20,30,10)=20 -> 100.
    # t4: mean(30,10)=20 (one NaN) -> 100. t5: only 10 valid -> NaN.
    out = run(computed(pm_avg=3, pm_min=2), pm25=[10, 20, 30, 10, NAN, NAN])
    assert_same(out, [NAN, 75, 100, 100, 100, NAN])


def test_future_value_does_not_change_earlier_aqi():
    m = computed(pm_avg=3, pm_min=2)
    a = run(m, pm25=[10, 20, 30, 10, 5])
    b = run(m, pm25=[10, 20, 30, 10, 40])
    assert_same(a[:4], b[:4])
    assert_same(a[:4], [NAN, 75, 100, 100])
    # t4 differs: mean(30,10,5)=15 -> 75 ; mean(30,10,40)=26.666 -> 26.6 ->
    # 26.6: 99/19.9*(26.6-20.1)+101 = 32.337..+101 = 133.34 -> 133
    assert a[4] == 75
    assert b[4] == 133


def test_min_valid_hours_strict():
    # window 3, min 3: only t2 (10,20,30 -> 20 -> 100) has 3 valid values
    out = run(computed(pm_avg=3, pm_min=3), pm25=[10, 20, 30, NAN])
    assert_same(out, [NAN, NAN, 100, NAN])


def test_average_is_truncated_before_interpolation():
    # mean(10.0,10.1,10.1)=10.0667 -> truncated 10.0 -> 50 (untruncated would be in the gap -> NaN)
    out = run(computed(pm_avg=3, pm_min=3), pm25=[10.0, 10.1, 10.1])
    assert_same(out, [NAN, NAN, 50])


def test_negative_concentration_is_not_valid():
    out = run(computed(), pm25=[-1.0, 5.0], o3=[NAN, NAN])
    assert_same(out, [NAN, 25])


# ---- maximum over pollutants, NaN handling, no imputation ------------------

def test_maximum_over_pollutants():
    # t0: pm25 30 -> 150, o3 60 -> 60 => 150 ; t1: pm25 5 -> 25, o3 90 -> 90 => 90
    out = run(computed(), pm25=[30.0, 5.0], o3=[60.0, 90.0])
    assert_same(out, [150, 90])


def test_missing_pollutant_ignored_when_other_available():
    # t0: pm25 NaN, o3 70 -> 70 ; t1: pm25 15 -> 75, o3 NaN -> 75
    out = run(computed(), pm25=[NAN, 15.0], o3=[70.0, NAN])
    assert_same(out, [70, 75])


def test_nan_when_no_sub_index_available():
    out = run(computed(), pm25=[NAN, 100.0], o3=[NAN, 500.0])
    assert np.isnan(out).all()


def test_absent_column_gives_all_nan_for_that_pollutant():
    out = run(computed(), pm25=[5.0, NAN])
    assert_same(out, [25, NAN])


def test_no_imputation_or_smoothing():
    # NaN gaps stay NaN with window 1; neighbours do not fill them
    out = run(computed(), pm25=[5.0, NAN, NAN, 15.0, NAN])
    assert_same(out, [25, NAN, NAN, 75, NAN])


# ---- published-value path -------------------------------------------------

def test_published_values_kept_and_invalid_become_nan():
    pub = TruthMethod("published_value")
    out = run(pub, us_aqi=[42, 0, 500, -1, 501, NAN, float("inf"), 37.5])
    assert_same(out, [42, 0, 500, NAN, NAN, NAN, NAN, 37.5])


def test_published_path_does_not_fill_gaps():
    out = run(TruthMethod("published_value"), us_aqi=[10, NAN, 30])
    assert_same(out, [10, NAN, 30])


# ---- cross_check ----------------------------------------------------------

def test_cross_check_tiny_fixture():
    pub = [10, 20, 30, NAN, 50, NAN]
    rec = [10, 21, 33, 40, NAN, NAN]
    r = cross_check(pub, rec)
    # compared at idx 0,1,2 ; exact only idx 0 ; max |diff| = 3 ; mismatch at idx 3,4
    assert r["compared"] == 3
    assert r["exact_agreement_fraction"] == pytest.approx(1 / 3)
    assert r["max_abs_difference"] == 3.0
    assert r["nan_mismatch"] == 2


def test_cross_check_perfect_agreement():
    r = cross_check([1, 2, NAN], [1, 2, NAN])
    assert r == {
        "compared": 2,
        "exact_agreement_fraction": 1.0,
        "max_abs_difference": 0.0,
        "nan_mismatch": 0,
    }


def test_cross_check_nothing_comparable():
    r = cross_check([NAN, 1], [2, NAN])
    assert r["compared"] == 0
    assert r["exact_agreement_fraction"] is None
    assert r["max_abs_difference"] is None
    assert r["nan_mismatch"] == 2


def test_cross_check_shape_mismatch_raises():
    with pytest.raises(ValueError):
        cross_check([1, 2], [1])


# ---- TruthMethod validation -----------------------------------------------

AVG = {"pm25": 3, "o3": 1}
MIN = {"pm25": 2, "o3": 1}


def test_unknown_method_rejected():
    with pytest.raises(ValueError, match="unknown truth method"):
        TruthMethod("guess")


def test_computed_requires_table():
    with pytest.raises(ValueError, match="needs table"):
        TruthMethod("computed", averaging_hours=AVG, min_valid_hours=MIN)


def test_computed_requires_averaging_hours():
    with pytest.raises(ValueError, match="needs table"):
        TruthMethod("computed", table=TEST_TABLE, min_valid_hours=MIN)


def test_computed_requires_min_valid_hours():
    with pytest.raises(ValueError, match="needs table"):
        TruthMethod("computed", table=TEST_TABLE, averaging_hours=AVG)


def test_computed_missing_pollutant_hours_rejected():
    with pytest.raises(ValueError, match="missing averaging/min_valid"):
        TruthMethod("computed", table=TEST_TABLE,
                    averaging_hours={"pm25": 3}, min_valid_hours=MIN)


def test_computed_min_valid_above_window_rejected():
    with pytest.raises(ValueError, match="invalid window"):
        TruthMethod("computed", table=TEST_TABLE,
                    averaging_hours=AVG, min_valid_hours={"pm25": 4, "o3": 1})


def test_published_method_needs_no_table():
    assert TruthMethod("published_value").table is None
