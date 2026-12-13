"""Metric suite (Phase D-A, Requirements 8.1-8.5, 8.7, 8.9, 8.15, 9.8, 9.9).

All inputs are arrays aligned to the same Common_Origin_Set. ``y_pred`` is the
CLIPPED forecast (``ForecastResult.values``), NaN where the forecast is invalid.

The metric functions never drop NaN silently. ``mae`` and ``rmse`` propagate
NaN; ``category_accuracy`` and ``recall_above_100`` raise ``ValueError`` on NaN.
``evaluate_method`` is the only place that handles invalid forecasts: primary
metrics become None (not available) and a separate block labelled
``diagnostic=True`` holds the metrics over origins with a finite forecast.

Pooling covers only the Eligible_Locations passed in; every other location is
ignored. Standard library and NumPy only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Mapping, Optional

import numpy as np

from app.classifier import classify_aqi

__all__ = [
    "THRESHOLD",
    "mae",
    "rmse",
    "category_accuracy",
    "recall_above_100",
    "count_events_above_100",
    "MetricValues",
    "MethodMetrics",
    "evaluate_method",
    "relative_mae_reduction",
    "location_win",
    "LocationRow",
    "location_table",
    "PooledMetrics",
    "pool",
    "pooled_relative_mae_reduction",
    "count_location_wins",
]

THRESHOLD = 100.0


def _arrays(y_true, y_pred):
    t = np.asarray(y_true, dtype=np.float64).ravel()
    p = np.asarray(y_pred, dtype=np.float64).ravel()
    if t.shape != p.shape:
        raise ValueError(f"y_true and y_pred differ in length: {t.shape[0]} vs {p.shape[0]}")
    return t, p


def _require_no_nan(p: np.ndarray, name: str) -> None:
    if np.isnan(p).any():
        raise ValueError(f"{name}: y_pred contains NaN (Invalid_Forecast); use evaluate_method")


def mae(y_true, y_pred) -> float:
    """Mean absolute error. NaN in y_pred propagates; empty input gives NaN."""
    t, p = _arrays(y_true, y_pred)
    if t.size == 0:
        return float("nan")
    return float(np.mean(np.abs(t - p)))


def rmse(y_true, y_pred) -> float:
    """Root mean squared error. NaN in y_pred propagates; empty input gives NaN."""
    t, p = _arrays(y_true, y_pred)
    if t.size == 0:
        return float("nan")
    return float(math.sqrt(np.mean((t - p) ** 2)))


def category_accuracy(y_true, y_pred) -> float:
    """Share of origins where classify_aqi(forecast) equals classify_aqi(observed)."""
    t, p = _arrays(y_true, y_pred)
    _require_no_nan(p, "category_accuracy")
    if t.size == 0:
        return float("nan")
    hits = sum(1 for a, b in zip(t, p) if classify_aqi(float(a)) == classify_aqi(float(b)))
    return hits / t.size


def count_events_above_100(y_true) -> int:
    """Number of observed values above 100 (category USG or worse)."""
    t = np.asarray(y_true, dtype=np.float64).ravel()
    return int(np.count_nonzero(t > THRESHOLD))


def recall_above_100(y_true, y_pred) -> Optional[float]:
    """Recall over events (y_true > 100). A forecast is positive when the clipped
    forecast is > 100 (category USG or worse). None when there are no events."""
    t, p = _arrays(y_true, y_pred)
    _require_no_nan(p, "recall_above_100")
    events = t > THRESHOLD
    n_events = int(np.count_nonzero(events))
    if n_events == 0:
        return None
    return int(np.count_nonzero(events & (p > THRESHOLD))) / n_events


@dataclass(frozen=True)
class MetricValues:
    """Metrics over one set of origins, plus the sufficient statistics for pooling."""

    n_origins: int
    mae: Optional[float]
    rmse: Optional[float]
    category_accuracy: Optional[float]
    recall_above_100: Optional[float]
    events_above_100: int
    abs_error_sum: float
    sq_error_sum: float
    correct_categories: int
    event_hits: int
    diagnostic: bool = False


def _values(t: np.ndarray, p: np.ndarray, diagnostic: bool) -> MetricValues:
    """Metrics over finite forecasts only (callers guarantee no NaN in p)."""
    n = int(t.size)
    if n == 0:
        return MetricValues(0, None, None, None, None, 0, 0.0, 0.0, 0, 0, diagnostic)
    events = t > THRESHOLD
    n_events = int(np.count_nonzero(events))
    return MetricValues(
        n_origins=n,
        mae=mae(t, p),
        rmse=rmse(t, p),
        category_accuracy=category_accuracy(t, p),
        recall_above_100=recall_above_100(t, p),
        events_above_100=n_events,
        abs_error_sum=float(np.sum(np.abs(t - p))),
        sq_error_sum=float(np.sum((t - p) ** 2)),
        correct_categories=sum(
            1 for a, b in zip(t, p) if classify_aqi(float(a)) == classify_aqi(float(b))
        ),
        event_hits=int(np.count_nonzero(events & (p > THRESHOLD))),
        diagnostic=diagnostic,
    )


@dataclass(frozen=True)
class MethodMetrics:
    """Metrics of one method at one location and Horizon.

    When ``invalid_count`` > 0 the primary metrics (mae, rmse, category_accuracy,
    recall_above_100) are None (not available) and ``diagnostic`` holds the same
    metrics over the origins with a finite forecast, with ``diagnostic.diagnostic``
    True. ``n_origins`` and ``events_above_100`` always cover the full origin set.
    """

    n_origins: int
    mae: Optional[float]
    rmse: Optional[float]
    category_accuracy: Optional[float]
    recall_above_100: Optional[float]
    events_above_100: int
    invalid_count: int
    values: Optional[MetricValues]  # primary sufficient statistics; None if invalid
    diagnostic: Optional[MetricValues]  # None when there are no invalid forecasts

    @property
    def available(self) -> bool:
        return self.invalid_count == 0


def evaluate_method(y_true, y_pred) -> MethodMetrics:
    """Evaluate one method at one location and Horizon (Requirements 8.1-8.5, 8.8, 8.15)."""
    t, p = _arrays(y_true, y_pred)
    invalid = np.isnan(p)
    invalid_count = int(np.count_nonzero(invalid))
    n = int(t.size)
    events = count_events_above_100(t)
    if invalid_count == 0:
        v = _values(t, p, False)
        return MethodMetrics(n, v.mae, v.rmse, v.category_accuracy, v.recall_above_100,
                             events, 0, v, None)
    ok = ~invalid
    diag = _values(t[ok], p[ok], True)
    return MethodMetrics(n, None, None, None, None, events, invalid_count, None, diag)


def relative_mae_reduction(candidate_mae: float, baseline_mae: float) -> float:
    """1 - candidate/baseline. Baseline 0: 0.0 if candidate is 0, else -inf."""
    if baseline_mae == 0:
        return 0.0 if candidate_mae == 0 else float("-inf")
    return 1.0 - candidate_mae / baseline_mae


def location_win(candidate_mae_3h: Optional[float], persistence_mae_3h: Optional[float]) -> bool:
    """Strictly lower candidate 3-hour MAE. Not available on either side is not a win."""
    if candidate_mae_3h is None or persistence_mae_3h is None:
        return False
    if math.isnan(candidate_mae_3h) or math.isnan(persistence_mae_3h):
        return False
    return candidate_mae_3h < persistence_mae_3h


@dataclass(frozen=True)
class LocationRow:
    location: str
    eligible: bool
    persistence_mae_3h: Optional[float]
    candidate_mae_3h: Optional[float]
    relative_reduction: Optional[float]
    location_win: bool
    candidate_invalid_count: int = 0


def location_table(per_location: Mapping[str, tuple], eligible_locations: Iterable[str] = ()) -> list:
    """One row per location (eligible or not), sorted by location id.

    ``per_location`` maps location -> (persistence_3h, candidate_3h), both
    ``MethodMetrics`` at the 3-hour Horizon. ``eligible_locations`` only sets the
    ``eligible`` flag; it does not filter rows.
    """
    eligible = set(eligible_locations)
    rows = []
    for loc in sorted(per_location):
        pers, cand = per_location[loc]
        pm, cm = pers.mae, cand.mae
        red = relative_mae_reduction(cm, pm) if pm is not None and cm is not None else None
        rows.append(LocationRow(loc, loc in eligible, pm, cm, red,
                                location_win(cm, pm), cand.invalid_count))
    return rows


@dataclass(frozen=True)
class PooledMetrics:
    """Pooled metrics over the Eligible_Locations only (origin-weighted)."""

    locations: tuple
    n_origins: int
    mae: Optional[float]
    rmse: Optional[float]
    category_accuracy: Optional[float]
    recall_above_100: Optional[float]
    events_above_100: int
    invalid_count: int
    diagnostic: Optional[MetricValues]  # pooled over finite origins; None if no invalid

    @property
    def available(self) -> bool:
        return self.invalid_count == 0


def _pool_values(vals: list, diagnostic: bool) -> MetricValues:
    n = sum(v.n_origins for v in vals)
    events = sum(v.events_above_100 for v in vals)
    if n == 0:
        return MetricValues(0, None, None, None, None, events, 0.0, 0.0, 0, 0, diagnostic)
    abs_sum = math.fsum(v.abs_error_sum for v in vals)
    sq_sum = math.fsum(v.sq_error_sum for v in vals)
    correct = sum(v.correct_categories for v in vals)
    hits = sum(v.event_hits for v in vals)
    return MetricValues(
        n_origins=n,
        mae=abs_sum / n,
        rmse=math.sqrt(sq_sum / n),
        category_accuracy=correct / n,
        recall_above_100=None if events == 0 else hits / events,
        events_above_100=events,
        abs_error_sum=abs_sum,
        sq_error_sum=sq_sum,
        correct_categories=correct,
        event_hits=hits,
        diagnostic=diagnostic,
    )


def pool(per_location_results: Mapping[str, MethodMetrics], eligible_locations: Iterable[str]) -> PooledMetrics:
    """Pool ``MethodMetrics`` over ONLY ``eligible_locations``; others are ignored.

    Pooled MAE = sum of absolute errors / total origins. If any eligible location
    has an invalid forecast, the pooled primary metrics are None and the pooled
    diagnostic block covers finite-forecast origins of all eligible locations.
    The pooled event count covers all origins of the eligible locations.
    """
    locs = tuple(sorted(set(eligible_locations)))
    missing = [loc for loc in locs if loc not in per_location_results]
    if missing:
        raise KeyError(f"eligible locations without results: {missing}")
    results = [per_location_results[loc] for loc in locs]
    n = sum(r.n_origins for r in results)
    events = sum(r.events_above_100 for r in results)
    invalid = sum(r.invalid_count for r in results)
    if invalid == 0:
        pv = _pool_values([r.values for r in results], False)
        return PooledMetrics(locs, n, pv.mae, pv.rmse, pv.category_accuracy,
                             pv.recall_above_100, events, 0, None)
    diag_parts = [r.values if r.values is not None else r.diagnostic for r in results]
    diag = _pool_values(diag_parts, True)
    return PooledMetrics(locs, n, None, None, None, None, events, invalid, diag)


def pooled_relative_mae_reduction(candidate: PooledMetrics, baseline: PooledMetrics) -> Optional[float]:
    """Pooled relative MAE reduction vs a baseline; None if either MAE is not available."""
    if candidate.mae is None or baseline.mae is None:
        return None
    return relative_mae_reduction(candidate.mae, baseline.mae)


def count_location_wins(rows: Iterable[LocationRow], eligible_locations: Iterable[str]) -> int:
    """Location_Win count over the Eligible_Locations only."""
    eligible = set(eligible_locations)
    return sum(1 for r in rows if r.location in eligible and r.location_win)
