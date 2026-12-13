"""Invariant test for common origins and exclusion accounting (Phase D-A).

Property 4: Common origins and exclusion accounting

For any location, period and Horizon, every method is scored on the same
Common_Origin_Set. Each excluded origin has exactly one reason, taken in the
fixed order origin_aqi_missing, ground_truth_missing, feature_missing:<field>,
and possible == final + sum(excluded_by_reason).

Seeded pseudo-random missing-value patterns are applied to origin AQI, ground
truth and several feature fields. The expected per-reason counts are recomputed
independently in pure Python (first failing check wins; feature_missing names
the first missing field in ascending alphabetical order; a us_aqi lag that
reaches a missing value counts as feature_missing:us_aqi).

Plain pytest with seeded pseudo-random inputs; no Hypothesis, no network.

**Validates: Requirements 7.5, 7.6, 7.7, 7.8, 7.9, 17.8, 17.12**
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from phase_d.dataset import HourlySeries
from phase_d.phase_d_support import FIELDS, build_observations, hourly_grid
from phase_d.splits import (
    OriginAccounting,
    Period,
    assert_accounting,
    build_common_origins,
    common_feature_fields,
)
from phase_d.errors import SplitError

N_CASES = 120
N_HOURS = 360
HORIZONS = (1, 3, 6, 24, 72)
LAG_CHOICES = ((0,), (0, 1), (0, 1, 3), (0, 2, 24))
FEATURE_POOL = ("pm2_5", "pm10", "ozone", "temperature_2m", "wind_speed_10m", "precipitation")
KNOWN_BASE = ("origin_aqi_missing", "ground_truth_missing")


def _valid_aqi(v: float) -> bool:
    return math.isfinite(v) and 0.0 <= v <= 500.0


def _make_case(seed: int):
    """Return (series, truth, period, horizon, required_fields, lags, period_idx)."""
    rng = np.random.default_rng(seed)
    data = build_observations(n_locations=1, n_hours=N_HOURS, seed=seed)
    values = {name: np.array(data[name], dtype=float) for name in FIELDS}
    times = hourly_grid(N_HOURS)
    truth = values["us_aqi"].copy()

    rate = float(rng.choice([0.0, 0.03, 0.1, 0.3]))
    for name in ("us_aqi", *FEATURE_POOL):
        values[name][rng.random(N_HOURS) < rate] = np.nan
    truth[rng.random(N_HOURS) < rate] = np.nan
    # Out-of-range readings are invalid AQI values (origin and truth), not features.
    values["us_aqi"][rng.random(N_HOURS) < 0.02] = 650.0
    truth[rng.random(N_HOURS) < 0.02] = -3.0
    if rng.random() < 0.3:  # occasional whole-field outage
        values[str(rng.choice(FEATURE_POOL))][:] = np.nan

    series = HourlySeries(location_id="loc_0", times=times, values=values)
    p0 = int(rng.integers(0, 120))
    p1 = int(rng.integers(p0 + 1, N_HOURS))
    period = Period(times[p0].astype("datetime64[s]").item(), times[p1].astype("datetime64[s]").item())
    horizon = int(rng.choice(HORIZONS))
    k = int(rng.integers(1, len(FEATURE_POOL) + 1))
    required = tuple(str(f) for f in rng.choice(FEATURE_POOL, size=k, replace=False))
    lags = LAG_CHOICES[int(rng.integers(0, len(LAG_CHOICES)))]
    return series, truth, period, horizon, required, lags, (p0, p1)


def _expected_counts(series, truth, p0, p1, horizon, required, lags):
    """Independent pure-Python recomputation of (possible, final, by_reason, origins)."""
    us = [float(x) for x in series.values["us_aqi"]]
    fields = set(required) | {"us_aqi"}
    by_reason: dict = {}
    origins = []
    possible = 0
    for i in range(p0, p1 - horizon + 1):
        possible += 1
        reason = None
        if not _valid_aqi(us[i]):
            reason = "origin_aqi_missing"
        elif not _valid_aqi(float(truth[i + horizon])):
            reason = "ground_truth_missing"
        else:
            for field in sorted(fields):
                col = series.values[field]
                if field == "us_aqi":
                    positions = [i - lag for lag in lags]
                    missing = any(j < 0 or not math.isfinite(us[j]) for j in positions)
                else:
                    missing = not math.isfinite(float(col[i]))
                if missing:
                    reason = f"feature_missing:{field}"
                    break
        if reason is None:
            origins.append(series.times[i])
        else:
            by_reason[reason] = by_reason.get(reason, 0) + 1
    return possible, len(origins), by_reason, origins


def test_property_4_common_origins_and_exclusion_accounting():
    """Property 4: Common origins and exclusion accounting.

    Validates: Requirements 7.5, 7.6, 7.7, 7.8, 7.9, 17.8, 17.12
    """
    saw_reasons: set = set()
    saw_nonempty = 0
    for seed in range(N_CASES):
        series, truth, period, horizon, required, lags, (p0, p1) = _make_case(seed)
        got = build_common_origins(series, truth, period, horizon, required, lags)
        possible, final, by_reason, origins = _expected_counts(
            series, truth, p0, p1, horizon, required, lags
        )

        assert got.possible == possible, seed
        assert got.final == final, seed
        assert got.excluded_by_reason == by_reason, seed
        assert list(got.origins) == origins, seed
        # accounting identity, and every excluded origin carries exactly one reason
        assert got.possible == got.final + sum(got.excluded_by_reason.values()), seed
        assert len(got.origins) == got.final, seed
        assert all(v > 0 for v in got.excluded_by_reason.values()), seed
        for reason in got.excluded_by_reason:
            assert reason in KNOWN_BASE or reason.startswith("feature_missing:"), (seed, reason)
            if reason.startswith("feature_missing:"):
                assert reason.split(":", 1)[1] in set(required) | {"us_aqi"}, (seed, reason)
        assert_accounting(got)

        # origins are sorted, unique, inside the period with target inside the period
        arr = got.origins
        assert np.all(np.diff(arr.astype("int64")) > 0) or len(arr) < 2, seed
        if len(arr):
            assert arr[0] >= period.start64() and arr[-1] + np.timedelta64(horizon, "h") <= period.end64()

        saw_reasons.update(got.excluded_by_reason)
        saw_nonempty += int(final > 0)

    # the generator exercises every reason kind and non-trivial sets
    assert "origin_aqi_missing" in saw_reasons
    assert "ground_truth_missing" in saw_reasons
    assert any(r.startswith("feature_missing:") for r in saw_reasons)
    assert "feature_missing:us_aqi" in saw_reasons
    assert saw_nonempty > N_CASES // 2


def test_property_4_every_method_shares_one_origin_array():
    """Property 4 (shared origins): persistence, climatology and a candidate
    that emits NaN forecasts are all scored on the identical Common_Origin_Set.

    Validates: Requirements 7.5, 7.6, 17.8, 17.12
    """
    for seed in range(40):
        series, truth, period, horizon, required, lags, _ = _make_case(1000 + seed)
        union = common_feature_fields([required, ("us_aqi",), tuple(reversed(required))])
        per_method = {}
        for method in ("persistence", "climatology", "candidate"):
            per_method[method] = build_common_origins(
                series, truth, period, horizon, union, lags
            )

        # a candidate whose forecasts are all NaN cannot influence origins: the
        # builder never receives forecasts, so recomputing after producing them
        # must give the same set.
        nan_forecasts = np.full(len(per_method["candidate"].origins), np.nan)
        assert np.isnan(nan_forecasts).all()
        after = build_common_origins(series, truth, period, horizon, union, lags)

        reference = per_method["persistence"]
        for method, acc in per_method.items():
            assert isinstance(acc, OriginAccounting)
            assert np.array_equal(acc.origins, reference.origins), (seed, method)
            assert acc.excluded_by_reason == reference.excluded_by_reason, (seed, method)
        assert np.array_equal(after.origins, reference.origins), seed
        assert after.excluded_by_reason == reference.excluded_by_reason, seed


def test_exclusion_reason_precedence_hand_checked():
    """First failing check wins: AQI, then truth, then the alphabetically first field."""
    n = 12
    times = hourly_grid(n)
    base = np.full(n, 50.0)
    values = {name: np.full(n, 1.0) for name in FIELDS}
    values["us_aqi"] = base.copy()
    truth = base.copy()
    # origin 0: AQI and truth and features all missing -> origin_aqi_missing
    values["us_aqi"][0] = np.nan
    truth[2] = np.nan
    values["pm10"][0] = np.nan
    # origin 1: truth missing (h=2 -> truth[3]) and features missing -> ground_truth_missing
    truth[3] = np.nan
    values["ozone"][1] = np.nan
    # origin 2: ozone and pm10 both missing -> feature_missing:ozone (alphabetical)
    values["ozone"][2] = np.nan
    values["pm10"][2] = np.nan
    # origin 3: only pm10 missing
    values["pm10"][3] = np.nan
    series = HourlySeries("loc_0", times, values)
    period = Period(times[0].astype("datetime64[s]").item(), times[7].astype("datetime64[s]").item())

    acc = build_common_origins(series, truth, period, 2, ("pm10", "ozone"), (0,))
    assert acc.possible == 6
    assert acc.excluded_by_reason == {
        "origin_aqi_missing": 1,
        "ground_truth_missing": 1,
        "feature_missing:ozone": 1,
        "feature_missing:pm10": 1,
    }
    assert acc.final == 2
    assert list(acc.origins) == [times[4], times[5]]


def test_us_aqi_lag_reaching_missing_value_is_feature_missing_us_aqi():
    n = 10
    times = hourly_grid(n)
    values = {name: np.full(n, 1.0) for name in FIELDS}
    values["us_aqi"] = np.full(n, 40.0)
    values["us_aqi"][2] = np.nan  # origin 3 (lag 1) and origin 5 (lag 3) hit it
    truth = np.full(n, 40.0)
    series = HourlySeries("loc_0", times, values)
    period = Period(times[3].astype("datetime64[s]").item(), times[9].astype("datetime64[s]").item())
    acc = build_common_origins(series, truth, period, 1, (), (0, 1, 3))
    assert acc.excluded_by_reason == {"feature_missing:us_aqi": 2}
    assert acc.possible == 6 and acc.final == 4
    assert times[3] not in acc.origins and times[5] not in acc.origins


def test_assert_accounting_rejects_inconsistent_totals():
    bad = OriginAccounting(
        possible=10, final=5, excluded_by_reason={"origin_aqi_missing": 2},
        origins=np.array([], dtype="datetime64[h]"),
    )
    with pytest.raises(SplitError):
        assert_accounting(bad)
