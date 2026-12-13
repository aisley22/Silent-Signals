"""Ground_Truth_AQI: published value or computed from pollutants.

No imputation, interpolation or smoothing of the result is ever done. Only
preceding hours (current hour included) are used for averaging.
"""

import math
from dataclasses import dataclass
from typing import Mapping, Optional

import numpy as np

from app.validation import validate_aqi
from phase_d.aqi_tables import AqiTable

_METHODS = ("published_value", "computed")


@dataclass(frozen=True)
class TruthMethod:
    method: str
    table: Optional[AqiTable] = None
    averaging_hours: Optional[Mapping[str, int]] = None
    min_valid_hours: Optional[Mapping[str, int]] = None

    def __post_init__(self):
        if self.method not in _METHODS:
            raise ValueError(f"unknown truth method {self.method!r}")
        if self.method == "computed":
            if self.table is None or self.averaging_hours is None or self.min_valid_hours is None:
                raise ValueError(
                    "computed truth needs table, averaging_hours and min_valid_hours"
                )
            for pol in self.table.breakpoints:
                if pol not in self.averaging_hours or pol not in self.min_valid_hours:
                    raise ValueError(f"missing averaging/min_valid hours for {pol!r}")
                avg, need = self.averaging_hours[pol], self.min_valid_hours[pol]
                if avg < 1 or need < 1 or need > avg:
                    raise ValueError(
                        f"invalid window for {pol!r}: averaging {avg}, min valid {need}"
                    )


def _published(series) -> np.ndarray:
    raw = np.asarray(series.values["us_aqi"], dtype=float)
    out = np.full(raw.shape, np.nan, dtype=float)
    for i, v in enumerate(raw):
        checked = validate_aqi(float(v)) if np.isfinite(v) else None
        if checked is not None:
            out[i] = checked
    return out


def _rolling_mean(values: np.ndarray, window: int, min_valid: int) -> np.ndarray:
    """Mean over the preceding ``window`` rows (current included) of valid
    (finite, non-negative) values; NaN if fewer than ``min_valid`` are valid."""
    n = len(values)
    valid = np.isfinite(values) & (values >= 0)
    clean = np.where(valid, values, 0.0)
    total = np.zeros(n)
    count = np.zeros(n, dtype=int)
    for lag in range(window):
        if lag >= n:
            break
        total[lag:] += clean[: n - lag]
        count[lag:] += valid[: n - lag]
    out = np.full(n, np.nan)
    ok = count >= min_valid
    out[ok] = total[ok] / count[ok]
    return out


def _truncate(conc: float, decimals: int) -> float:
    scale = 10.0 ** decimals
    return math.floor(conc * scale + 1e-9) / scale


def _sub_index(conc: float, breakpoints) -> float:
    """EPA linear interpolation, rounded half up. NaN if outside every band."""
    for lo, hi, ilo, ihi in breakpoints:
        if lo <= conc <= hi:
            value = (ihi - ilo) / (hi - lo) * (conc - lo) + ilo
            return float(math.floor(value + 0.5))
    return float("nan")


def _computed(series, method: TruthMethod) -> np.ndarray:
    table = method.table
    n = len(series.times)
    subs = []
    for pol, bps in table.breakpoints.items():
        sub = np.full(n, np.nan)
        if pol in series.values:
            conc = np.asarray(series.values[pol], dtype=float)
            avg = _rolling_mean(
                conc, method.averaging_hours[pol], method.min_valid_hours[pol]
            )
            decimals = table.truncation_decimals[pol]
            for i, c in enumerate(avg):
                if np.isfinite(c):
                    sub[i] = _sub_index(_truncate(float(c), decimals), bps)
        subs.append(sub)
    out = np.full(n, np.nan)
    if subs:
        stack = np.vstack(subs)
        any_valid = np.isfinite(stack).any(axis=0)
        out[any_valid] = np.nanmax(stack[:, any_valid], axis=0)
    return out


def ground_truth_aqi(series, method: TruthMethod) -> np.ndarray:
    """Ground_Truth_AQI aligned with ``series.times``; NaN marks missing."""
    if method.method == "published_value":
        return _published(series)
    return _computed(series, method)


def cross_check(published, recomputed) -> dict:
    """Summarize agreement between published and recomputed AQI arrays."""
    a = np.asarray(published, dtype=float)
    b = np.asarray(recomputed, dtype=float)
    if a.shape != b.shape:
        raise ValueError("published and recomputed must have the same shape")
    fa, fb = np.isfinite(a), np.isfinite(b)
    both = fa & fb
    diff = np.abs(a[both] - b[both])
    compared = int(both.sum())
    return {
        "compared": compared,
        "exact_agreement_fraction": float((diff == 0).sum() / compared) if compared else None,
        "max_abs_difference": float(diff.max()) if compared else None,
        "nan_mismatch": int((fa != fb).sum()),
    }
