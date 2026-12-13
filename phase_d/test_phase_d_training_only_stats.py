"""Invariant test for Property 3 (Phase D-A, task 7.4).

Property 3: Training-only statistics. Changing any Validation_Period or
Test_Period value leaves the scaling statistics (mean, std), the climatology
table and the fitted model parameters (coef, intercept) byte-identical; changing
a Train_Period value changes them (guard against a vacuous test).

Plain pytest with seeded pseudo-random series. No Hypothesis, no network.
The Test_Period is never read through the sealed accessor: its values are
perturbed in the input arrays BEFORE ``SealedPeriods`` is built, and only
``.train()`` feeds the fitting code.

**Validates: Requirements 6.5, 6.10, 10.5**
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from phase_d.baselines import fit_climatology
from phase_d.dataset import HourlySeries
from phase_d.features import build_features, build_targets
from phase_d.models import HORIZONS, fit_ridge
from phase_d.splits import Period, SealedPeriods, SplitSpec, build_common_origins

FIELDS = ("us_aqi", "pm2_5", "temperature_2m")
LOCATIONS = ("loc_a", "loc_b", "loc_c")
N_TRAIN, N_VAL, N_TEST, EMBARGO = 500, 150, 150, 24
START = np.datetime64("2024-01-01T00", "h")
ALPHA = 1.5

CANDIDATE = SimpleNamespace(
    name="ridge_test",
    us_aqi_lags_hours=(0, 1, 3),
    pollutants_at_origin=("pm2_5",),
    weather_at_origin=("temperature_2m",),
    hour_of_day=True,
    feature_fields=("pm2_5", "temperature_2m", "us_aqi"),
)


def _idx_range(first: int, n: int) -> slice:
    return slice(first, first + n)


# Index ranges on the common hourly grid: train, embargo, validation, embargo, test.
TRAIN = _idx_range(0, N_TRAIN)
VAL = _idx_range(N_TRAIN + EMBARGO, N_VAL)
TEST = _idx_range(N_TRAIN + EMBARGO + N_VAL + EMBARGO, N_TEST)
N_TOTAL = TEST.stop


def _hour_period(sl: slice) -> Period:
    first = START + np.timedelta64(sl.start, "h")
    last = START + np.timedelta64(sl.stop - 1, "h")
    return Period.from_iso(str(first) + ":00:00", str(last) + ":00:00")


SPEC = SplitSpec(
    train=_hour_period(TRAIN),
    validation=_hour_period(VAL),
    test=_hour_period(TEST),
    embargo_hours=EMBARGO,
)


def _make_inputs(seed: int) -> dict:
    """Multi-location seeded raw arrays: location -> field -> float64 array."""
    rng = np.random.default_rng(seed)
    hours = np.arange(N_TOTAL)
    data: dict = {}
    for loc in LOCATIONS:
        aqi = 60 + 25 * np.sin(2 * np.pi * hours / 24 + rng.uniform(0, 6)) + rng.normal(0, 6, N_TOTAL)
        data[loc] = {
            "us_aqi": np.clip(aqi, 0, 500),
            "pm2_5": np.abs(aqi / 2.5 + rng.normal(0, 3, N_TOTAL)),
            "temperature_2m": 15 + 8 * np.sin(2 * np.pi * hours / 24) + rng.normal(0, 2, N_TOTAL),
        }
    return data


def _perturb(data: dict, sl: slice, seed: int) -> dict:
    """Copy of ``data`` with every field replaced by random values inside ``sl``."""
    rng = np.random.default_rng(seed)
    out = {loc: {f: v.copy() for f, v in fields.items()} for loc, fields in data.items()}
    n = sl.stop - sl.start
    for loc in LOCATIONS:
        for f in FIELDS:
            out[loc][f][sl] = rng.uniform(0.0, 400.0, n) * rng.choice([0.1, 1.0, 3.0], n)
    return out


def _fit_everything(data: dict) -> dict:
    """Build SealedPeriods, then fit ONLY from ``.train()``."""
    times = START + np.arange(N_TOTAL) * np.timedelta64(1, "h")
    series = {
        loc: HourlySeries(location_id=loc, times=times.copy(), values={f: v.copy() for f, v in data[loc].items()})
        for loc in LOCATIONS
    }
    train = SealedPeriods(series, SPEC).train()

    climatology = fit_climatology({loc: (s.times, s.values["us_aqi"]) for loc, s in train.items()})

    result: dict = {"climatology": {loc: climatology.means[loc].tobytes() for loc in LOCATIONS}}
    for h in HORIZONS:
        X_parts, y_parts = [], []
        for loc, s in train.items():
            acc = build_common_origins(
                s,
                s.values["us_aqi"],
                SPEC.train,
                h,
                CANDIDATE.feature_fields,
                CANDIDATE.us_aqi_lags_hours,
            )
            assert len(acc.origins) > 100
            fm = build_features(s, acc.origins, CANDIDATE)
            y, _ = build_targets(s.values["us_aqi"], s, acc.origins, h, "delta_from_persistence")
            X_parts.append(fm.X)
            y_parts.append(y)
        model = fit_ridge(np.vstack(X_parts), np.concatenate(y_parts), ALPHA, fm.names, h)
        result[h] = {
            "mean": model.mean.tobytes(),
            "std": model.std.tobytes(),
            "coef": model.coef.tobytes(),
            "intercept": np.float64(model.intercept).tobytes(),
        }
    return result


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 4])
def test_validation_and_test_values_do_not_change_fitted_statistics(seed: int) -> None:
    base = _make_inputs(seed)
    baseline = _fit_everything(base)

    for name, sl in (("validation", VAL), ("test", TEST)):
        for k in range(3):
            changed = _perturb(base, sl, seed * 1000 + k)
            # The perturbation really changed the input inside the period.
            assert not np.array_equal(changed["loc_a"]["us_aqi"][sl], base["loc_a"]["us_aqi"][sl])
            assert _fit_everything(changed) == baseline, f"{name} values leaked into fitting"

    both = _perturb(_perturb(base, VAL, seed + 77), TEST, seed + 78)
    assert _fit_everything(both) == baseline


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_train_values_do_change_fitted_statistics(seed: int) -> None:
    """Non-vacuity: perturbing Train values changes every kind of statistic."""
    base = _make_inputs(seed)
    baseline = _fit_everything(base)
    changed = _fit_everything(_perturb(base, slice(100, 400), seed + 5))

    assert changed["climatology"] != baseline["climatology"]
    for h in HORIZONS:
        for key in ("mean", "std", "coef", "intercept"):
            assert changed[h][key] != baseline[h][key], (h, key)


def test_same_input_gives_byte_identical_fit() -> None:
    base = _make_inputs(11)
    assert _fit_everything(base) == _fit_everything({l: {f: v.copy() for f, v in d.items()} for l, d in base.items()})
