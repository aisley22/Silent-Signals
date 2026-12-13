"""Feature matrix and target construction (Requirements 6.4, 10.6, 10.7, 17.13).

Every feature uses only values observed at or before the origin ``t``. The
forward offset ``t + horizon`` appears only in ``build_targets``.

``CandidateConfig.feature_count`` counts ``hour_of_day`` as ONE feature (it
is only used for the selection tie-break on simplicity), although it is
encoded here as TWO columns, ``hod_sin`` and ``hod_cos``. ``X.shape[1]`` can
therefore exceed ``feature_count`` by one.

NaN in a required value stays NaN in X: the Common_Origin_Set already
guarantees completeness and nothing is imputed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

TARGET_MODES = ("delta_from_persistence",)

_HOUR = np.timedelta64(1, "h")


@dataclass(frozen=True)
class FeatureMatrix:
    X: np.ndarray  # float64, shape (len(origins), len(names))
    names: tuple
    fields: tuple  # sorted data fields used by the candidate


def us_aqi_lags(candidate: Any) -> tuple:
    """Lags (hours before the origin) of us_aqi the candidate reads."""
    return tuple(int(lag) for lag in candidate.us_aqi_lags_hours)


def required_fields(candidate: Any) -> tuple:
    """Sorted data fields the candidate reads from the table."""
    return tuple(sorted(set(candidate.feature_fields)))


def lookup(series_times: np.ndarray, origins: np.ndarray, offset_hours: int) -> np.ndarray:
    """Integer positions of ``origins + offset_hours`` on the regular hourly grid.

    Returns int64 positions; -1 marks a position outside the grid.
    """
    times = np.asarray(series_times, dtype="datetime64[h]")
    org = np.asarray(origins, dtype="datetime64[h]")
    if len(times) == 0:
        return np.full(org.shape, -1, dtype=np.int64)
    pos = ((org - times[0]) // _HOUR).astype(np.int64) + int(offset_hours)
    bad = (pos < 0) | (pos >= len(times))
    return np.where(bad, -1, pos)


def _take(values: np.ndarray, pos: np.ndarray) -> np.ndarray:
    out = np.full(pos.shape, np.nan, dtype=np.float64)
    ok = pos >= 0
    out[ok] = np.asarray(values, dtype=np.float64)[pos[ok]]
    return out


def build_features(series: Any, origins: np.ndarray, candidate: Any) -> FeatureMatrix:
    """Feature matrix with one row per origin, using values at or before it."""
    origins = np.asarray(origins, dtype="datetime64[h]")
    cols: list = []
    names: list = []

    lags = us_aqi_lags(candidate)
    for lag in lags:
        if lag < 0:
            raise ValueError(f"us_aqi lag must be >= 0, got {lag}")
        pos = lookup(series.times, origins, -lag)
        cols.append(_take(series.values["us_aqi"], pos))
        names.append("us_aqi" if lag == 0 else f"us_aqi_lag{lag}")

    at_origin = lookup(series.times, origins, 0)
    for field in (*candidate.pollutants_at_origin, *candidate.weather_at_origin):
        cols.append(_take(series.values[field], at_origin))
        names.append(field)

    if candidate.hour_of_day:
        hour = (origins - origins.astype("datetime64[D]")).astype("timedelta64[h]").astype(np.int64)
        angle = 2.0 * np.pi * hour.astype(np.float64) / 24.0
        cols.append(np.sin(angle))
        names.append("hod_sin")
        cols.append(np.cos(angle))
        names.append("hod_cos")

    if cols:
        X = np.column_stack(cols).astype(np.float64)
    else:
        X = np.empty((len(origins), 0), dtype=np.float64)
    return FeatureMatrix(X=X, names=tuple(names), fields=required_fields(candidate))


def build_targets(
    truth: np.ndarray,
    series: Any,
    origins: np.ndarray,
    horizon: int,
    target_mode: str,
) -> tuple:
    """Return ``(y, persistence)`` for ``target_mode``.

    ``delta_from_persistence``: persistence = us_aqi[t], y = truth[t+horizon] -
    persistence, so a forecast is ``y_hat = persistence + delta_hat``.
    ``truth`` is aligned with ``series.times``.
    """
    if target_mode not in TARGET_MODES:
        raise ValueError(f"unknown target_mode {target_mode!r}; known: {TARGET_MODES}")
    persistence = _take(series.values["us_aqi"], lookup(series.times, origins, 0))
    future = _take(truth, lookup(series.times, origins, int(horizon)))
    return future - persistence, persistence
