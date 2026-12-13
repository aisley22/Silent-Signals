"""Chronological split, leakage check and sealed Test_Period access (Phase D-A).

Standard library and NumPy only. No clock, environment or network access.

Sections:
    1. Periods and split specification
    2. Split validation
    3. Leakage assertion
    4. Test-stage token and sealed accessor
    5. (task 5.2 adds: common origins, OriginAccounting, eligible_locations)
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from phase_d.dataset import HourlySeries
from phase_d.errors import SealedAccessError, SplitError

_HOUR = _dt.timedelta(hours=1)
PERIOD_NAMES = ("train", "validation", "test")
MIN_EMBARGO_HOURS = 24


# ---------------------------------------------------------------------------
# 1. Periods and split specification
# ---------------------------------------------------------------------------


def _to_naive_utc(value: Any) -> _dt.datetime:
    """Convert an ISO string or datetime to a naive UTC datetime."""
    if isinstance(value, str):
        text = value.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            value = _dt.datetime.fromisoformat(text)
        except ValueError as exc:
            raise SplitError(f"invalid timestamp {value!r}") from exc
    if not isinstance(value, _dt.datetime):
        raise SplitError(f"invalid timestamp {value!r}")
    if value.tzinfo is not None:
        value = value.astimezone(_dt.timezone.utc).replace(tzinfo=None)
    return value


@dataclass(frozen=True)
class Period:
    """Inclusive range of hourly UTC timestamps (naive UTC datetimes)."""

    start: _dt.datetime
    end: _dt.datetime

    def first_hour(self) -> _dt.datetime:
        """First whole hour at or after ``start``."""
        floor = self.start.replace(minute=0, second=0, microsecond=0)
        return floor if floor == self.start else floor + _HOUR

    def last_hour(self) -> _dt.datetime:
        """Last whole hour at or before ``end``."""
        return self.end.replace(minute=0, second=0, microsecond=0)

    def is_empty(self) -> bool:
        return self.end < self.start or self.first_hour() > self.last_hour()

    def start64(self) -> np.datetime64:
        return np.datetime64(self.first_hour(), "h")

    def end64(self) -> np.datetime64:
        return np.datetime64(self.last_hour(), "h")

    def mask(self, times: np.ndarray) -> np.ndarray:
        """Boolean mask of ``times`` (datetime64[h]) inside the period, inclusive."""
        return (times >= self.start64()) & (times <= self.end64())

    @classmethod
    def from_iso(cls, start: Any, end: Any) -> "Period":
        return cls(_to_naive_utc(start), _to_naive_utc(end))


@dataclass(frozen=True)
class SplitSpec:
    train: Period
    validation: Period
    test: Period
    embargo_hours: int

    def periods(self) -> tuple[tuple[str, Period], ...]:
        return (
            ("train", self.train),
            ("validation", self.validation),
            ("test", self.test),
        )


def split_spec_from_config(splits: Any) -> SplitSpec:
    """Build a SplitSpec from config's SplitDates (or a Preregistration's ``splits``).

    Accepts an object with ``train``, ``validation``, ``test`` (each a
    ``(start, end)`` pair of ISO strings) and ``embargo_hours``. A
    Preregistration is also accepted (its ``splits`` attribute is used).
    """
    splits = getattr(splits, "splits", splits)
    periods = {}
    for name in PERIOD_NAMES:
        pair = getattr(splits, name, None)
        if pair is None:
            raise SplitError(f"split period '{name}' is not defined")
        periods[name] = Period.from_iso(pair[0], pair[1])
    return SplitSpec(
        periods["train"], periods["validation"], periods["test"], int(splits.embargo_hours)
    )


# ---------------------------------------------------------------------------
# 2. Split validation
# ---------------------------------------------------------------------------


def required_embargo_hours(horizons: Sequence[int]) -> int:
    if not horizons:
        raise SplitError("at least one horizon is required")
    return max(max(int(h) for h in horizons), MIN_EMBARGO_HOURS)


def validate_split(spec: SplitSpec, horizons: Sequence[int]) -> None:
    """Raise SplitError unless the split is ordered, non-empty, non-overlapping
    and separated by an Embargo of at least max(max(horizons), 24) hours.

    Records are never shuffled across periods; the split is purely chronological.
    """
    required = required_embargo_hours(horizons)
    for name, period in spec.periods():
        if period.is_empty():
            raise SplitError(f"{name} period is empty (start {period.start}, end {period.end})")
    if spec.embargo_hours < required:
        raise SplitError(
            f"embargo_hours {spec.embargo_hours} is below the required {required} "
            "(largest horizon, at least 24)"
        )
    embargo = _dt.timedelta(hours=spec.embargo_hours)
    ordered = spec.periods()
    for (name_a, a), (name_b, b) in zip(ordered, ordered[1:]):
        if b.first_hour() <= a.last_hour():
            raise SplitError(f"{name_a} and {name_b} periods overlap or are out of order")
        gap = b.first_hour() - a.last_hour()
        if gap < embargo:
            raise SplitError(
                f"gap between {name_a} and {name_b} periods is "
                f"{gap / _HOUR:g} hours, below embargo_hours {spec.embargo_hours}"
            )


# ---------------------------------------------------------------------------
# 3. Leakage assertion
# ---------------------------------------------------------------------------


def _as_hour_array(times: Any) -> np.ndarray:
    if isinstance(times, np.ndarray) and times.dtype.kind == "M":
        return times.astype("datetime64[h]")
    items = [
        t.astype("datetime64[h]") if isinstance(t, np.datetime64) else np.datetime64(_to_naive_utc(t), "h")
        for t in times
    ]
    return np.array(items, dtype="datetime64[h]")


def assert_no_leakage(
    train_times: Iterable[Any],
    validation_times: Iterable[Any],
    test_start: Any,
    embargo_hours: int,
    horizons: Sequence[int],
) -> None:
    """Raise SplitError naming the first offending record.

    A Train or Validation record offends when its timestamp, or its target hour
    (timestamp + horizon, for any horizon), is not earlier than
    ``test_start - embargo_hours``.
    """
    limit = np.datetime64(_to_naive_utc(test_start), "h") - np.timedelta64(int(embargo_hours), "h")
    for label, raw in (("train", train_times), ("validation", validation_times)):
        arr = _as_hour_array(raw)
        for idx, t in enumerate(arr):
            if t >= limit:
                raise SplitError(
                    f"leakage: {label} record {idx} at {t} is not earlier than "
                    f"test start minus embargo ({limit})"
                )
            for h in horizons:
                target = t + np.timedelta64(int(h), "h")
                if target >= limit:
                    raise SplitError(
                        f"leakage: {label} record {idx} at {t} has target hour {target} "
                        f"(horizon {int(h)}) not earlier than test start minus embargo ({limit})"
                    )


# ---------------------------------------------------------------------------
# 4. Test-stage token and sealed accessor
# ---------------------------------------------------------------------------

_TOKEN_NONCE = object()


class TestStageToken:
    """Capability required by ``SealedPeriods.test``.

    Do not construct directly; use ``issue_test_stage_token()``.
    """

    __test__ = False  # not a pytest test class
    __slots__ = ("_nonce",)

    def __init__(self, _nonce: object = None) -> None:
        if _nonce is not _TOKEN_NONCE:
            raise SealedAccessError("TestStageToken may only be issued by issue_test_stage_token()")
        object.__setattr__(self, "_nonce", _nonce)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("TestStageToken is immutable")


def issue_test_stage_token() -> TestStageToken:
    """Issue the token that unseals Test_Period data.

    MUST be called ONLY by the test stage in ``phase_d/run.py``, after every
    sealing guard (frozen pre-registration, selection recorded, hashes verified,
    one-stage invocation, no prior test run) has passed. No other code path may
    call this function.
    """
    return TestStageToken(_TOKEN_NONCE)


def _is_valid_token(token: object) -> bool:
    return isinstance(token, TestStageToken) and getattr(token, "_nonce", None) is _TOKEN_NONCE


def _restrict(series: HourlySeries, period: Period) -> HourlySeries:
    """Copy of ``series`` limited to ``period`` (inclusive, NaN-preserving)."""
    mask = period.mask(series.times)
    return HourlySeries(
        location_id=series.location_id,
        times=series.times[mask].copy(),
        values={k: np.asarray(v)[mask].copy() for k, v in series.values.items()},
    )


class SealedPeriods:
    """Period-restricted access to the full series.

    The full series is held privately (name-mangled ``__series``); there is no
    attribute or method that returns it. ``train()`` and ``validation()`` return
    copies sliced to their own period, so no row beyond the period (and no view
    of the underlying arrays) is exposed. ``test(token)`` raises
    SealedAccessError immediately unless given a valid TestStageToken.
    """

    __slots__ = ("__series", "__spec")

    def __init__(self, series_by_location: Mapping[str, HourlySeries], spec: SplitSpec) -> None:
        object.__setattr__(self, "_SealedPeriods__series", dict(series_by_location))
        object.__setattr__(self, "_SealedPeriods__spec", spec)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("SealedPeriods is immutable")

    def __repr__(self) -> str:
        return "SealedPeriods(<sealed>)"

    def __reduce__(self):
        raise TypeError("SealedPeriods cannot be pickled or copied")

    def _slice(self, period: Period) -> dict[str, HourlySeries]:
        return {loc: _restrict(s, period) for loc, s in self.__series.items()}

    def train(self) -> dict[str, HourlySeries]:
        return self._slice(self.__spec.train)

    def validation(self) -> dict[str, HourlySeries]:
        return self._slice(self.__spec.validation)

    def test(self, token: object) -> dict[str, HourlySeries]:
        if not _is_valid_token(token):
            raise SealedAccessError("Test_Period data is sealed; a TestStageToken is required")
        return self._slice(self.__spec.test)


# ---------------------------------------------------------------------------
# 5. Common origins (task 5.2 adds content below this line)
# ---------------------------------------------------------------------------

import math as _math
from app.validation import validate_aqi as _validate_aqi
from phase_d.config import EXCLUSION_REASON_ORDER

_FEATURE_PREFIX = "feature_missing"


@dataclass(frozen=True)
class OriginAccounting:
    """Origin counts and the Common_Origin_Set for one location, period, Horizon.

    ``possible`` counts every hourly t with t and t + horizon inside the period.
    ``excluded_by_reason`` holds only reasons that occurred; each excluded origin
    has exactly one. ``origins`` is the sorted datetime64[h] Common_Origin_Set.
    Invariant: sum(excluded_by_reason.values()) + final == possible.
    """

    possible: int
    final: int
    excluded_by_reason: dict
    origins: np.ndarray


def assert_accounting(accounting: OriginAccounting) -> None:
    """Raise SplitError unless possible == final + exclusions and len(origins) == final."""
    excluded = sum(accounting.excluded_by_reason.values())
    if accounting.possible != accounting.final + excluded:
        raise SplitError(
            f"origin accounting mismatch: possible {accounting.possible} != "
            f"final {accounting.final} + excluded {excluded}"
        )
    if len(accounting.origins) != accounting.final:
        raise SplitError(
            f"origin accounting mismatch: {len(accounting.origins)} origins "
            f"but final is {accounting.final}"
        )


def _values_at(series: HourlySeries, field: str, when: np.ndarray) -> np.ndarray:
    """Values of ``field`` at the datetime64[h] array ``when``; NaN where absent."""
    out = np.full(len(when), np.nan, dtype=float)
    raw = series.values.get(field)
    if raw is None or len(series.times) == 0:
        return out
    raw = np.asarray(raw, dtype=float)
    times = series.times.astype("datetime64[h]")
    pos = np.searchsorted(times, when)
    pos_c = np.minimum(pos, len(times) - 1)
    hit = (pos < len(times)) & (times[pos_c] == when)
    out[hit] = raw[pos_c[hit]]
    return out


def _valid_aqi_mask(values: np.ndarray) -> np.ndarray:
    return np.array([_validate_aqi(v) is not None for v in values], dtype=bool)


def build_common_origins(
    series: HourlySeries,
    truth: np.ndarray,
    period: Period,
    horizon: int,
    required_fields: Iterable[str],
    us_aqi_lags_hours: Sequence[int] = (0,),
    reason_order: Sequence[str] = EXCLUSION_REASON_ORDER,
) -> OriginAccounting:
    """Common_Origin_Set and exclusion accounting for one location/period/Horizon.

    Possible origins: every hourly t with t and t + horizon inside ``period``
    (inclusive), whatever data is present. Each excluded origin gets exactly one
    reason, the first failing check in ``reason_order``: ``origin_aqi_missing``
    (us_aqi at t not a valid 0..500 reading), ``ground_truth_missing``
    (``truth`` at t + horizon invalid; ``truth`` is aligned with ``series.times``),
    ``feature_missing:<field>`` (first missing field in ascending alphabetical
    order among ``required_fields`` at t, with us_aqi also required at t - lag for
    each lag; a missing lag value is reported as ``feature_missing:us_aqi``).
    Lag values before the period start are legitimate past observations.

    Every method (baselines and all registered candidates) must be scored on the
    returned ``origins``. Invalid forecasts must never change origins or
    eligibility; this function never sees forecasts.
    """
    horizon = int(horizon)
    if horizon < 1:
        raise SplitError(f"horizon must be positive, got {horizon}")
    for reason in reason_order:
        if reason not in ("origin_aqi_missing", "ground_truth_missing", _FEATURE_PREFIX):
            raise SplitError(f"unknown exclusion reason {reason!r}")
    truth = np.asarray(truth, dtype=float)
    if len(truth) != len(series.times):
        raise SplitError("truth must be aligned with series.times")
    if period.is_empty():
        grid = np.array([], dtype="datetime64[h]")
    else:
        last = period.end64() - np.timedelta64(horizon, "h")
        if last < period.start64():
            grid = np.array([], dtype="datetime64[h]")
        else:
            grid = np.arange(period.start64(), last + np.timedelta64(1, "h"), np.timedelta64(1, "h"))
    n = len(grid)
    lags = tuple(int(x) for x in us_aqi_lags_hours)
    fields = set(required_fields)
    if any(lag != 0 for lag in lags):
        fields.add("us_aqi")

    reason_of = np.full(n, "", dtype=object)
    open_ = np.ones(n, dtype=bool)

    def claim(fail: np.ndarray, label) -> None:
        hit = open_ & fail
        reason_of[hit] = label
        open_[hit] = False

    for reason in reason_order:
        if reason == "origin_aqi_missing":
            claim(~_valid_aqi_mask(_values_at(series, "us_aqi", grid)), reason)
        elif reason == "ground_truth_missing":
            target = grid + np.timedelta64(horizon, "h")
            tr = np.full(n, np.nan)
            if len(series.times):
                times = series.times.astype("datetime64[h]")
                pos = np.minimum(np.searchsorted(times, target), len(times) - 1)
                hit = times[pos] == target
                tr[hit] = truth[pos[hit]]
            claim(~_valid_aqi_mask(tr), reason)
        else:
            for field in sorted(fields):
                bad = ~np.isfinite(_values_at(series, field, grid))
                if field == "us_aqi":
                    for lag in lags:
                        bad |= ~np.isfinite(
                            _values_at(series, field, grid - np.timedelta64(lag, "h"))
                        )
                claim(bad, f"{_FEATURE_PREFIX}:{field}")

    excluded: dict = {}
    for label in reason_of[~open_]:
        excluded[label] = excluded.get(label, 0) + 1
    result = OriginAccounting(
        possible=int(n),
        final=int(open_.sum()),
        excluded_by_reason=excluded,
        origins=grid[open_].copy(),
    )
    assert_accounting(result)
    return result


def common_feature_fields(candidates_features: Iterable[Any], baseline_fields: Iterable[str] = ("us_aqi",)) -> tuple:
    """Sorted union of fields used by all registered candidates and baselines.

    Items of ``candidates_features`` are CandidateConfig objects (their
    ``feature_fields`` are used) or plain iterables of field names.
    """
    fields = set(baseline_fields)
    for item in candidates_features:
        fields.update(getattr(item, "feature_fields", item))
    return tuple(sorted(fields))


def build_all_origins(
    series_by_location: Mapping[str, HourlySeries],
    truth_by_location: Mapping[str, np.ndarray],
    spec: SplitSpec,
    horizons: Sequence[int],
    required_fields: Iterable[str],
    us_aqi_lags_hours: Sequence[int] = (0,),
) -> dict:
    """Nested ``dict[period_name][horizon][location_id] -> OriginAccounting``
    for train, validation and test. Depends only on observed data and truth,
    never on forecasts; all methods use these same origins."""
    required = tuple(required_fields)
    out: dict = {}
    for name, period in spec.periods():
        out[name] = {}
        for h in horizons:
            out[name][int(h)] = {
                loc: build_common_origins(
                    series, truth_by_location[loc], period, int(h), required, us_aqi_lags_hours
                )
                for loc, series in series_by_location.items()
            }
    return out


def eligible_locations(accounting_by_location: Mapping[str, OriginAccounting], min_days: int = 90) -> tuple:
    """Sorted tuple of location ids with Common_Origin_Set origins (Test_Period,
    3-hour Horizon) on at least ``min_days`` distinct UTC calendar days.

    Inputs are OriginAccounting objects only, never forecasts or model output,
    so an Invalid_Forecast can never change eligibility.
    """
    eligible = []
    for loc, acc in accounting_by_location.items():
        days = np.unique(np.asarray(acc.origins).astype("datetime64[D]"))
        if len(days) >= min_days:
            eligible.append(loc)
    return tuple(sorted(eligible))
