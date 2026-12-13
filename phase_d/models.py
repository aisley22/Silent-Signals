"""Ridge regression in NumPy (Phase D-A, Requirements 10.1, 10.4-10.6, 6.5).

Closed form (Z'Z + alpha*I)^-1 Z'y on standardized features with an
UNPENALIZED intercept. Standardization uses the TRAIN rows only (zero std
becomes 1.0). One model per Horizon. Target mode ``delta_from_persistence``:
the model predicts a delta and the raw forecast is ``persistence + delta_hat``.
Raw forecasts are NOT clipped here; the caller applies
``phase_d.forecasts.finalize_forecast``.

Sealing: every fitting and tuning function takes Train and Validation arrays
only and has no parameter that can carry Test_Period data. Nothing in this
module reads a Test_Period value. Standard library and NumPy only; no clock,
environment or network access.
"""

from __future__ import annotations

import platform
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import numpy as np

from phase_d.forecasts import finalize_forecast

__all__ = [
    "HORIZONS",
    "HorizonData",
    "RidgeModel",
    "AlphaTuning",
    "CandidateFit",
    "fit_ridge",
    "validation_mae",
    "tune_alpha",
    "fit_candidate",
]

HORIZONS: tuple[int, ...] = (1, 3, 6)


@dataclass(frozen=True)
class HorizonData:
    """Arrays of one Horizon for one period (Train or Validation).

    ``X``: features (n, p). ``y``: delta target = truth - persistence (n,).
    ``persistence``: us_aqi at the origin (n,), used to rebuild the forecast.
    """

    X: np.ndarray
    y: np.ndarray
    persistence: np.ndarray


@dataclass(frozen=True)
class RidgeModel:
    alpha: float
    feature_names: tuple
    mean: np.ndarray
    std: np.ndarray
    coef: np.ndarray  # coefficients on the standardized features
    intercept: float
    horizon: int

    def predict_delta(self, X: np.ndarray) -> np.ndarray:
        X = _check_X(X, len(self.feature_names))
        Z = (X - self.mean) / self.std
        return Z @ self.coef + self.intercept


@dataclass(frozen=True)
class AlphaTuning:
    alpha: float
    mean_mae: float
    mae_by_alpha: Mapping[float, float]  # finite alphas only
    excluded_alphas: tuple  # alphas with any non-finite prediction


@dataclass(frozen=True)
class CandidateFit:
    candidate_name: str
    models: Mapping[int, RidgeModel]
    tuned_alpha: Mapping[int, float]  # one alpha, replicated per Horizon
    validation_mae: Mapping[int, float]
    validation_mae_mean: float
    feature_names: tuple
    excluded_alphas: tuple
    record: Mapping[str, Any]


def _check_X(X: Any, n_features: int | None = None) -> np.ndarray:
    arr = np.asarray(X, dtype=np.float64)
    if arr.ndim != 2:
        raise ValueError("X must be a 2-D array")
    if n_features is not None and arr.shape[1] != n_features:
        raise ValueError(f"X has {arr.shape[1]} columns, expected {n_features}")
    if np.isnan(arr).any():
        raise ValueError("X contains NaN")
    return arr


def fit_ridge(
    X_train: np.ndarray,
    y_train: np.ndarray,
    alpha: float,
    feature_names: Sequence[str],
    horizon: int,
) -> RidgeModel:
    """Fit ridge on Train rows only (closed form, unpenalized intercept)."""
    X = _check_X(X_train)
    y = np.asarray(y_train, dtype=np.float64)
    if y.ndim != 1 or y.shape[0] != X.shape[0]:
        raise ValueError("y_train must be 1-D with one value per row of X_train")
    if np.isnan(y).any():
        raise ValueError("y_train contains NaN")
    if X.shape[0] == 0:
        raise ValueError("X_train has no rows")
    names = tuple(feature_names)
    if len(names) != X.shape[1]:
        raise ValueError("feature_names must match the columns of X_train")
    if not (np.isfinite(alpha) and alpha >= 0):
        raise ValueError("alpha must be a finite non-negative number")

    mean = X.mean(axis=0)
    std = X.std(axis=0)
    std = np.where(std == 0.0, 1.0, std)
    Z = (X - mean) / std
    # Centering the target and the (already centered) Z makes the intercept
    # equal to mean(y) and keeps it out of the penalty.
    y_mean = float(y.mean())
    p = Z.shape[1]
    A = Z.T @ Z + float(alpha) * np.eye(p)
    b = Z.T @ (y - y_mean)
    coef = np.linalg.solve(A, b) if p else np.empty(0, dtype=np.float64)
    return RidgeModel(
        alpha=float(alpha),
        feature_names=names,
        mean=mean,
        std=std,
        coef=coef,
        intercept=y_mean,
        horizon=int(horizon),
    )


def validation_mae(
    model: RidgeModel,
    validation: HorizonData,
    *,
    clip_min: float = 0.0,
    clip_max: float = 500.0,
) -> float:
    """MAE of the CLIPPED forecasts on Validation. NaN if any is non-finite."""
    delta = model.predict_delta(validation.X)
    raw = np.asarray(validation.persistence, dtype=np.float64) + delta
    res = finalize_forecast(raw, clip_min, clip_max)
    if res.invalid_count:
        return float("nan")
    truth = np.asarray(validation.persistence, dtype=np.float64) + np.asarray(
        validation.y, dtype=np.float64
    )
    return float(np.mean(np.abs(res.values - truth)))


def tune_alpha(
    train_data: Mapping[int, HorizonData],
    validation_data: Mapping[int, HorizonData],
    alpha_grid: Sequence[float],
    feature_names: Sequence[str],
    *,
    clip_min: float = 0.0,
    clip_max: float = 500.0,
) -> AlphaTuning:
    """Pick one alpha by the lowest Validation MAE averaged over the Horizons.

    Ties go to the larger alpha. An alpha with any non-finite prediction is
    excluded and reported; if none remain, ValueError is raised.
    """
    if not len(alpha_grid):
        raise ValueError("alpha_grid is empty")
    maes: dict[float, float] = {}
    excluded: list[float] = []
    for alpha in alpha_grid:
        per_h: list[float] = []
        for h in HORIZONS:
            tr, va = train_data[h], validation_data[h]
            model = fit_ridge(tr.X, tr.y, alpha, feature_names, h)
            per_h.append(validation_mae(model, va, clip_min=clip_min, clip_max=clip_max))
        mean = float(np.mean(per_h))
        if np.isfinite(mean):
            maes[float(alpha)] = mean
        else:
            excluded.append(float(alpha))
    if not maes:
        raise ValueError(
            f"every alpha produced non-finite predictions (excluded: {excluded})"
        )
    best = min(maes.values())
    chosen = max(a for a, m in maes.items() if m == best)
    return AlphaTuning(
        alpha=chosen,
        mean_mae=best,
        mae_by_alpha=maes,
        excluded_alphas=tuple(excluded),
    )


def fit_candidate(
    candidate: Any,
    train_data: Mapping[int, HorizonData],
    validation_data: Mapping[int, HorizonData],
    feature_names: Sequence[str],
    *,
    clip_min: float = 0.0,
    clip_max: float = 500.0,
) -> CandidateFit:
    """Tune alpha on Validation, then fit one model per Horizon on Train.

    Accepts Train and Validation data only.
    """
    for h in HORIZONS:
        if h not in train_data or h not in validation_data:
            raise ValueError(f"missing data for Horizon {h}")
    names = tuple(feature_names)
    tuning = tune_alpha(
        train_data, validation_data, candidate.alpha_grid, names,
        clip_min=clip_min, clip_max=clip_max,
    )
    models: dict[int, RidgeModel] = {}
    maes: dict[int, float] = {}
    for h in HORIZONS:
        tr = train_data[h]
        models[h] = fit_ridge(tr.X, tr.y, tuning.alpha, names, h)
        maes[h] = validation_mae(
            models[h], validation_data[h], clip_min=clip_min, clip_max=clip_max
        )
    record = {
        "candidate": candidate.name,
        "model": candidate.model,
        "target_mode": candidate.target_mode,
        "features": list(names),
        "hyperparameters": {
            "alpha_grid": [float(a) for a in candidate.alpha_grid],
            "alpha": tuning.alpha,
            "intercept_penalized": False,
            "standardization": "train_only",
            "clip": [clip_min, clip_max],
        },
        "excluded_alphas": list(tuning.excluded_alphas),
        "library_versions": {
            "numpy": np.__version__,
            "python": platform.python_version(),
        },
        "seed": None,  # ridge (closed form) has no randomness
    }
    return CandidateFit(
        candidate_name=candidate.name,
        models=models,
        tuned_alpha={h: tuning.alpha for h in HORIZONS},
        validation_mae=maes,
        validation_mae_mean=float(np.mean(list(maes.values()))),
        feature_names=names,
        excluded_alphas=tuning.excluded_alphas,
        record=record,
    )
