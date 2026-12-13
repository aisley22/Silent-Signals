"""Baseline forecasters for the Phase D evaluation harness.

Persistence_Baseline, Climatology_Baseline (Train_Period only) and the
Rules_Reference (existing ``classify_aqi``, called unchanged). Standard library
and NumPy only. No clock, environment or network.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np

from app.classifier import classify_aqi
from phase_d.errors import BaselineError

AQI_FIELD = "us_aqi"
HOURS_PER_DAY = 24


def _hours(times: Any) -> np.ndarray:
    return np.asarray(times).astype("datetime64[h]")


def persistence(series: Any, origins: Any, horizon: int) -> np.ndarray:
    """Predict the origin-hour ``us_aqi`` for every Horizon (NaN if absent).

    ``horizon`` is accepted only for a uniform baseline signature.
    """
    origins = _hours(origins)
    out = np.full(len(origins), np.nan, dtype=float)
    raw = series.values.get(AQI_FIELD)
    if raw is None or len(series.times) == 0 or len(origins) == 0:
        return out
    raw = np.asarray(raw, dtype=float)
    times = _hours(series.times)
    pos = np.searchsorted(times, origins)
    pos_c = np.minimum(pos, len(times) - 1)
    hit = (pos < len(times)) & (times[pos_c] == origins)
    out[hit] = raw[pos_c[hit]]
    return out


def _hour_of_day(times: np.ndarray) -> np.ndarray:
    return (times.astype("datetime64[h]").astype("int64") % HOURS_PER_DAY).astype(int)


@dataclass(frozen=True)
class ClimatologyTable:
    """Mean finite Train_Period truth per location and UTC hour of day.

    ``means[location_id]`` is a length-24 float array; NaN marks an hour with
    no Train_Period value.
    """

    means: Mapping[str, np.ndarray]

    def predict(self, location_id: str, origins: Any, horizon: int) -> np.ndarray:
        """Table value for the target hour of day, (origin + horizon) UTC."""
        if location_id not in self.means:
            raise BaselineError(
                f"no climatology fitted for location {location_id!r}"
            )
        origins = _hours(origins)
        target = origins + np.timedelta64(int(horizon), "h")
        hod = _hour_of_day(target)
        table = self.means[location_id]
        out = table[hod]
        missing = np.isnan(out)
        if missing.any():
            hour = int(hod[np.argmax(missing)])
            raise BaselineError(
                f"location {location_id!r} has no Train_Period value for hour of day {hour}"
            )
        return out


def fit_climatology(train_truth_by_location: Mapping[str, Any]) -> ClimatologyTable:
    """Fit from Train_Period data only.

    ``train_truth_by_location``: location_id -> (times datetime64[h],
    ground-truth AQI floats), taken from ``SealedPeriods.train()``. Non-finite
    truth values are ignored.
    """
    means: dict[str, np.ndarray] = {}
    for location_id, pair in train_truth_by_location.items():
        try:
            times, truth = pair
        except (TypeError, ValueError):
            raise BaselineError(
                f"climatology input for location {location_id!r} must be (times, truth)"
            ) from None
        times = _hours(times)
        truth = np.asarray(truth, dtype=float)
        if times.shape != truth.shape or times.ndim != 1:
            raise BaselineError(
                f"times and truth differ in shape for location {location_id!r}"
            )
        finite = np.isfinite(truth)
        hod = _hour_of_day(times[finite])
        vals = truth[finite]
        sums = np.bincount(hod, weights=vals, minlength=HOURS_PER_DAY)
        counts = np.bincount(hod, minlength=HOURS_PER_DAY)
        table = np.full(HOURS_PER_DAY, np.nan, dtype=float)
        have = counts > 0
        table[have] = sums[have] / counts[have]
        means[str(location_id)] = table
    return ClimatologyTable(means=means)


def rules_reference(aqi: Any) -> str:
    """Category from the existing ``classify_aqi``, called unchanged."""
    return classify_aqi(aqi)


def rules_reference_categories(values: Any) -> list:
    """``rules_reference`` applied to each value (NaN gives ``"Unknown"``)."""
    out = []
    for v in np.asarray(values, dtype=float).ravel():
        out.append(classify_aqi(None if np.isnan(v) else float(v)))
    return out
