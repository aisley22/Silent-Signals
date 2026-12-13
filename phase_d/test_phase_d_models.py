"""Tests for phase_d.models and the no-lookahead rule of phase_d.features.

Validates: Requirements 10.1, 10.4, 11.2, 15.3.
"""

from __future__ import annotations

import inspect
import json
import platform
from types import SimpleNamespace

import numpy as np
import pytest

from phase_d import models
from phase_d.config import load_candidate
from phase_d.features import build_features
from phase_d.models import (
    HORIZONS,
    HorizonData,
    fit_candidate,
    fit_ridge,
    tune_alpha,
    validation_mae,
)


def _hd(X, y, persistence=None) -> HorizonData:
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    p = np.full(len(y), 100.0) if persistence is None else np.asarray(persistence, float)
    return HorizonData(X=X, y=y, persistence=p)


def _const_data(train_y, val_y, persistence=100.0):
    """One constant feature column: every alpha gives coef 0, intercept = mean(y)."""
    tr = {h: _hd(np.ones((len(train_y[h]), 1)), train_y[h]) for h in HORIZONS}
    va = {
        h: _hd(np.ones((len(val_y[h]), 1)), val_y[h], np.full(len(val_y[h]), persistence))
        for h in HORIZONS
    }
    return tr, va


def _write_candidate(tmp_path, alpha_grid, name="cand"):
    path = tmp_path / f"{name}.json"
    path.write_text(
        json.dumps(
            {
                "name": name,
                "model": "ridge",
                "target_mode": "delta_from_persistence",
                "features": {
                    "us_aqi_lags_hours": [0, 1],
                    "pollutants_at_origin": [],
                    "weather_at_origin": [],
                    "hour_of_day": False,
                },
                "alpha_grid": alpha_grid,
            }
        ),
        encoding="utf-8",
    )
    return load_candidate(path)


# ---------------------------------------------------------------- closed form

def test_closed_form_matches_hand_solved_example():
    # X=[1,3] -> mean 2, std 1, Z=[-1,1]. y=[0,4] -> mean 2, centered [-2,2].
    # Z'Z = 2, Z'(y-ybar) = 4, so coef = 4/(2+alpha); alpha=2 -> 1. intercept = 2.
    m = fit_ridge(np.array([[1.0], [3.0]]), np.array([0.0, 4.0]), 2.0, ["f"], 1)
    assert m.mean[0] == 2.0 and m.std[0] == 1.0
    assert m.coef[0] == pytest.approx(1.0, abs=1e-12)
    assert m.intercept == pytest.approx(2.0, abs=1e-12)
    # X=5 -> Z=3 -> delta = 1*3 + 2 = 5
    assert m.predict_delta(np.array([[5.0]]))[0] == pytest.approx(5.0, abs=1e-12)


def test_closed_form_four_points_alpha_zero_is_ols():
    # y is exactly linear in X: y = 2x + 1; alpha=0 recovers it.
    X = np.array([[1.0], [2.0], [3.0], [4.0]])
    y = 2.0 * X[:, 0] + 1.0
    m = fit_ridge(X, y, 0.0, ["f"], 3)
    pred = m.predict_delta(np.array([[10.0]]))
    assert pred[0] == pytest.approx(21.0, abs=1e-9)
    # With alpha > 0 the coefficient shrinks by exactly Z'Z/(Z'Z+alpha) (Z'Z = n = 4).
    m2 = fit_ridge(X, y, 4.0, ["f"], 3)
    assert m2.coef[0] == pytest.approx(m.coef[0] * 4.0 / 8.0, rel=1e-12)


def test_intercept_not_penalized_even_for_huge_alpha():
    X = np.array([[1.0, 5.0], [2.0, -1.0], [3.0, 2.0], [9.0, 4.0]])
    y = np.array([10.0, 20.0, 31.0, 47.0])
    m = fit_ridge(X, y, 1e15, ["a", "b"], 1)
    assert m.intercept == float(y.mean())
    assert np.all(np.abs(m.coef) < 1e-6)


def test_zero_variance_column_gets_unit_std_and_zero_coef():
    X = np.array([[1.0, 7.0], [2.0, 7.0], [3.0, 7.0], [4.0, 7.0]])
    y = np.array([1.0, 2.0, 3.0, 4.0])
    m = fit_ridge(X, y, 0.5, ["a", "const"], 1)
    assert m.std[1] == 1.0
    assert m.coef[1] == 0.0
    assert np.all(np.isfinite(m.coef))
    # A different value in the constant column does not change the prediction
    # beyond its (zero) coefficient.
    p = m.predict_delta(np.array([[2.0, 7.0], [2.0, 7.0]]))
    assert p[0] == p[1]


def test_nan_in_X_raises():
    with pytest.raises(ValueError):
        fit_ridge(np.array([[1.0], [np.nan]]), np.array([0.0, 1.0]), 1.0, ["f"], 1)
    m = fit_ridge(np.array([[1.0], [3.0]]), np.array([0.0, 4.0]), 1.0, ["f"], 1)
    with pytest.raises(ValueError):
        m.predict_delta(np.array([[np.nan]]))


def test_predict_delta_rejects_wrong_column_count():
    m = fit_ridge(np.array([[1.0, 2.0], [3.0, 5.0]]), np.array([0.0, 4.0]), 1.0, ["a", "b"], 1)
    with pytest.raises(ValueError):
        m.predict_delta(np.array([[1.0, 2.0, 3.0]]))
    with pytest.raises(ValueError):
        m.predict_delta(np.array([[1.0]]))


# --------------------------------------------------------------- validation_mae

def test_validation_mae_uses_clipped_forecast():
    m = fit_ridge(np.ones((2, 1)), np.array([-20.0, -20.0]), 1.0, ["f"], 1)
    # persistence 10, delta_hat -20 -> raw -10 -> clipped 0; truth = 10 + (-10) = 0.
    va = _hd(np.ones((1, 1)), [-10.0], [10.0])
    assert validation_mae(m, va) == 0.0
    # Unclipped it would be |-10 - 0| = 10.
    assert validation_mae(m, va, clip_min=-100.0) == pytest.approx(10.0)


# ------------------------------------------------------------------ tune_alpha

def test_tune_alpha_averages_mae_over_three_horizons():
    # Constant feature: forecast = persistence + mean(train y), so
    # per-horizon MAE = mean |mean(train y) - val y|.
    train_y = {1: [2.0, 4.0], 3: [1.0, 1.0], 6: [-2.0, 2.0]}
    val_y = {1: [3.0, 5.0], 3: [0.0, 4.0], 6: [3.0, 3.0]}
    tr, va = _const_data(train_y, val_y)
    # h1: ybar 3 -> (0+2)/2 = 1; h3: ybar 1 -> (1+3)/2 = 2; h6: ybar 0 -> 3. Mean 2.
    res = tune_alpha(tr, va, [1.0], ["f"])
    assert res.alpha == 1.0
    assert res.mean_mae == pytest.approx(2.0)
    assert res.mae_by_alpha[1.0] == pytest.approx(2.0)
    assert res.excluded_alphas == ()


def test_alpha_tie_goes_to_larger_alpha():
    train_y = {h: [1.0, 3.0, 5.0] for h in HORIZONS}
    val_y = {h: [2.0, 4.0] for h in HORIZONS}
    tr, va = _const_data(train_y, val_y)
    for grid in ([0.1, 10.0, 1.0], [10.0, 1.0, 0.1], [1.0, 10.0, 0.1]):
        res = tune_alpha(tr, va, grid, ["f"])
        assert len(set(res.mae_by_alpha.values())) == 1  # identical MAE for all
        assert res.alpha == 10.0


def test_alpha_with_nonfinite_predictions_is_excluded_and_reported():
    # coef = 8/(2+alpha): alpha=0.5 gives 3.2, which overflows on a 1e308 input;
    # alpha=1e6 gives 8e-6, which stays finite.
    X = np.array([[1.0], [3.0]])
    y = np.array([0.0, 8.0])
    tr = {h: _hd(X, y) for h in HORIZONS}
    va = {h: _hd([[1e308]], [0.0], [100.0]) for h in HORIZONS}
    with np.errstate(all="ignore"):
        res = tune_alpha(tr, va, [0.5, 1e6], ["f"])
    assert res.excluded_alphas == (0.5,)
    assert 0.5 not in res.mae_by_alpha
    assert res.alpha == 1e6


def test_all_alphas_excluded_raises_value_error():
    X = np.array([[1.0], [3.0]])
    y = np.array([0.0, 8.0])
    tr = {h: _hd(X, y) for h in HORIZONS}
    va = {h: _hd([[1e308]], [0.0], [100.0]) for h in HORIZONS}
    with np.errstate(all="ignore"):
        with pytest.raises(ValueError):
            tune_alpha(tr, va, [0.5, 0.25], ["f"])


def test_empty_alpha_grid_raises():
    tr, va = _const_data({h: [1.0, 2.0] for h in HORIZONS}, {h: [1.0] for h in HORIZONS})
    with pytest.raises(ValueError):
        tune_alpha(tr, va, [], ["f"])


# ---------------------------------------------------------------- fit_candidate

def _random_data(seed):
    rng = np.random.default_rng(seed)
    tr, va = {}, {}
    for h in HORIZONS:
        Xt = rng.normal(size=(40, 2))
        yt = Xt @ np.array([1.5, -0.5]) + rng.normal(scale=0.3, size=40) + h
        Xv = rng.normal(size=(15, 2))
        yv = Xv @ np.array([1.5, -0.5]) + rng.normal(scale=0.3, size=15) + h
        tr[h] = _hd(Xt, yt, rng.uniform(20, 120, size=40))
        va[h] = _hd(Xv, yv, rng.uniform(20, 120, size=15))
    return tr, va


def test_fit_candidate_result_and_record(tmp_path):
    cand = _write_candidate(tmp_path, [0.01, 0.1, 1.0, 10.0])
    tr, va = _random_data(0)
    names = ("us_aqi", "us_aqi_lag1")
    fit = fit_candidate(cand, tr, va, names)

    assert set(fit.tuned_alpha) == {1, 3, 6}
    assert len({fit.tuned_alpha[h] for h in HORIZONS}) == 1
    alpha = fit.tuned_alpha[1]
    assert alpha in cand.alpha_grid
    assert all(fit.models[h].alpha == alpha for h in HORIZONS)

    assert set(fit.validation_mae) == {1, 3, 6}
    for h in HORIZONS:
        assert fit.validation_mae[h] == validation_mae(fit.models[h], va[h])
    assert fit.validation_mae_mean == pytest.approx(
        np.mean([fit.validation_mae[h] for h in HORIZONS])
    )

    rec = fit.record
    assert rec["features"] == list(names)
    assert rec["hyperparameters"]["alpha"] == alpha
    assert rec["hyperparameters"]["alpha_grid"] == [0.01, 0.1, 1.0, 10.0]
    assert rec["library_versions"]["numpy"] == np.__version__
    assert rec["library_versions"]["python"] == platform.python_version()
    assert rec["seed"] is None
    assert fit.candidate_name == "cand"
    assert fit.feature_names == names


def test_fit_candidate_is_deterministic(tmp_path):
    cand = _write_candidate(tmp_path, [0.01, 0.1, 1.0, 10.0])
    names = ("us_aqi", "us_aqi_lag1")
    a = fit_candidate(cand, *_random_data(7), names)
    b = fit_candidate(cand, *_random_data(7), names)
    assert a.tuned_alpha == b.tuned_alpha
    assert a.validation_mae == b.validation_mae
    assert a.validation_mae_mean == b.validation_mae_mean
    assert a.record == b.record
    for h in HORIZONS:
        assert a.models[h].coef.tobytes() == b.models[h].coef.tobytes()
        assert a.models[h].intercept == b.models[h].intercept
        assert a.models[h].mean.tobytes() == b.models[h].mean.tobytes()
        assert a.models[h].std.tobytes() == b.models[h].std.tobytes()


def test_fit_candidate_requires_all_horizons(tmp_path):
    cand = _write_candidate(tmp_path, [1.0])
    tr, va = _random_data(1)
    del va[3]
    with pytest.raises(ValueError):
        fit_candidate(cand, tr, va, ("us_aqi", "us_aqi_lag1"))


# ------------------------------------------------------------- sealing / no test

def test_fit_and_tune_functions_take_train_and_validation_only():
    for fn in (models.fit_ridge, models.validation_mae, models.tune_alpha, models.fit_candidate):
        for pname in inspect.signature(fn).parameters:
            assert "test" not in pname.lower(), (fn.__name__, pname)
    assert list(inspect.signature(models.tune_alpha).parameters)[:2] == [
        "train_data",
        "validation_data",
    ]
    assert list(inspect.signature(models.fit_candidate).parameters)[1:3] == [
        "train_data",
        "validation_data",
    ]
    assert list(inspect.signature(models.fit_ridge).parameters)[:2] == ["X_train", "y_train"]
    assert not any("test" in f.lower() for f in HorizonData.__dataclass_fields__)


# ------------------------------------------------------------ features: no lookahead

def _series(values_us_aqi, pm, temp, n):
    times = np.datetime64("2024-01-01T00", "h") + np.arange(n)
    return SimpleNamespace(
        times=times,
        values={"us_aqi": values_us_aqi, "pm2_5": pm, "temperature_2m": temp},
    )


def test_features_use_no_value_after_the_origin():
    n = 80
    rng = np.random.default_rng(3)
    base = _series(rng.uniform(10, 150, n), rng.uniform(1, 80, n), rng.uniform(-5, 30, n), n)
    cand = SimpleNamespace(
        us_aqi_lags_hours=(0, 1, 3, 24),
        pollutants_at_origin=("pm2_5",),
        weather_at_origin=("temperature_2m",),
        hour_of_day=True,
        feature_fields=("us_aqi", "pm2_5", "temperature_2m"),
    )
    for idx in (30, 41, 55, 70):
        origin = base.times[idx : idx + 1]
        ref = build_features(base, origin, cand)
        changed = _series(
            np.where(np.arange(n) > idx, -999.0, base.values["us_aqi"]),
            np.where(np.arange(n) > idx, np.nan, base.values["pm2_5"]),
            np.where(np.arange(n) > idx, 1e9, base.values["temperature_2m"]),
            n,
        )
        alt = build_features(changed, origin, cand)
        assert ref.names == alt.names
        assert ref.X.tobytes() == alt.X.tobytes()
        assert np.isfinite(ref.X).all()
