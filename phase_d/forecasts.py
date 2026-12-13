"""Invalid-forecast detection and clipping (Phase D-A, Requirement 8.8, 8.12-8.15).

Invalid_Forecast: a raw value that is missing (None), NaN, +inf or -inf, or that
cannot be converted to float, or whose conversion overflows to infinity. Invalid
values are never clipped or replaced; they stay NaN.

Clipping_Rule: only finite raw values are clipped to [lo, hi] (default 0 to 500).
Values exactly equal to a bound are not counted as clipped.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["ForecastResult", "finalize_forecast"]


def _to_float_array(raw) -> np.ndarray:
    """Convert to a float64 array. Unconvertible or overflowing items become NaN."""
    arr = raw if isinstance(raw, np.ndarray) else np.asarray(raw, dtype=object)
    if arr.dtype != object:
        try:
            return np.array(arr, dtype=np.float64)
        except (TypeError, ValueError, OverflowError):
            arr = arr.astype(object)
    flat = arr.ravel()
    out = np.empty(flat.shape[0], dtype=np.float64)
    for i, item in enumerate(flat):
        try:
            out[i] = np.nan if item is None else float(item)
        except (TypeError, ValueError, OverflowError):
            out[i] = np.nan
    return out.reshape(arr.shape)


@dataclass(frozen=True)
class ForecastResult:
    """Result of finalizing one set of raw forecasts.

    ``values`` holds clipped values, NaN where invalid. The raw statistics
    (``raw_below_min``, ``raw_above_max``, ``raw_min``, ``raw_max``) cover
    finite raw values only; ``raw_min``/``raw_max`` are NaN when there are none.
    """

    values: np.ndarray
    invalid_mask: np.ndarray
    clipped_mask: np.ndarray
    raw_below_min: int
    raw_above_max: int
    raw_min: float
    raw_max: float

    @property
    def total_count(self) -> int:
        return int(self.values.size)

    @property
    def invalid_count(self) -> int:
        return int(np.count_nonzero(self.invalid_mask))

    @property
    def clipped_count(self) -> int:
        return int(np.count_nonzero(self.clipped_mask))

    @property
    def clipped_percentage(self) -> float:
        """clipped_count / total_count * 100 (invalid values stay in the
        denominator); 0.0 when there are no forecasts."""
        total = self.total_count
        return 0.0 if total == 0 else self.clipped_count / total * 100.0


def finalize_forecast(raw, lo: float = 0.0, hi: float = 500.0) -> ForecastResult:
    """Flag invalid forecasts and clip finite ones to [lo, hi]."""
    if lo > hi:
        raise ValueError(f"lo ({lo}) must not exceed hi ({hi})")
    arr = _to_float_array(raw)
    finite = np.isfinite(arr)
    invalid_mask = ~finite

    below = finite & (arr < lo)
    above = finite & (arr > hi)
    clipped_mask = below | above

    values = np.full(arr.shape, np.nan, dtype=np.float64)
    values[finite] = np.minimum(np.maximum(arr[finite], lo), hi)

    if finite.any():
        raw_min = float(arr[finite].min())
        raw_max = float(arr[finite].max())
    else:
        raw_min = raw_max = float("nan")

    return ForecastResult(
        values=values,
        invalid_mask=invalid_mask,
        clipped_mask=clipped_mask,
        raw_below_min=int(np.count_nonzero(below)),
        raw_above_max=int(np.count_nonzero(above)),
        raw_min=raw_min,
        raw_max=raw_max,
    )
