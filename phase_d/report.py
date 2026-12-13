"""Deterministic report writing (Phase D-A, Requirements 6.7, 7.8, 8.13-8.15, 8.18,
10.6, 10.8, 10.14, 10.15, 11.3, 11.4, 12.8).

Two writers, one per stage:

* ``write_develop_report(out_dir, data)`` writes ``develop.json`` and ``develop.md``.
  It lists EVERY registered candidate on the Validation_Period only.
* ``write_test_report(out_dir, data)`` writes ``test.json`` and ``test.md``. It
  holds ONLY the Selected_Candidate and the baselines. ``TestReportData`` has one
  ``selected_candidate`` name and no field that can carry another candidate's
  results; the writer raises ``ValueError`` if any other candidate name appears.

The output directory is a function argument; this module never chooses or
creates a default location. There is no run timestamp, and no clock or
environment read. JSON is ``json.dumps(sort_keys=True, indent=2)`` with NaN and
infinity written as ``null`` (strict JSON). The first Markdown table is the
clipping summary. Standard library and NumPy only.

Conventions: ``location=None`` on a record means "pooled over the
Eligible_Locations". When ``invalid_count`` > 0 the writer forces the primary
metrics of that record to ``null`` and writes the ``diagnostic`` block (metrics
over finite-forecast origins), labelled ``"diagnostic": true``.
"""
from __future__ import annotations

import dataclasses
import json
import math
import sys
from dataclasses import dataclass, field
from enum import Enum
from importlib import metadata
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

import numpy as np

__all__ = [
    "BASELINE_NAMES",
    "Provenance",
    "PeriodBounds",
    "OriginAccountingRecord",
    "MethodRecord",
    "IntervalRecord",
    "LocationWinRecord",
    "CandidateDevelopResult",
    "DevelopReportData",
    "TestReportData",
    "environment_versions",
    "period_bounds_from_spec",
    "accounting_record",
    "method_record",
    "interval_records",
    "location_win_records",
    "write_develop_report",
    "write_test_report",
]

BASELINE_NAMES = ("persistence", "climatology")
_PRIMARY = ("mae", "rmse", "category_accuracy", "recall_above_100")


# --------------------------------------------------------------------- inputs
@dataclass(frozen=True)
class Provenance:
    """Identity of the run. All values are supplied by the caller (run.py)."""

    commit_hash: str
    python_version: str
    numpy_version: str
    pandas_version: Optional[str]  # None when pandas is not installed
    dataset_identifier: str
    dataset_sha256: str
    preregistration_sha256: str
    manifest_sha256: str
    # candidate name -> sha256 of its configuration file. Develop: every
    # registered candidate. Test: the Selected_Candidate only.
    candidate_config_sha256: Mapping[str, str]
    freeze_commit_hash: Optional[str] = None  # test report only


@dataclass(frozen=True)
class PeriodBounds:
    """Period boundaries as ISO-8601 strings (naive UTC)."""

    train_start: str
    train_end: str
    validation_start: str
    validation_end: str
    test_start: str
    test_end: str
    embargo_hours: int


@dataclass(frozen=True)
class OriginAccountingRecord:
    location: str
    period: str  # "validation" in develop; "test" in test
    horizon: int
    possible: int
    final: int
    excluded_by_reason: Mapping[str, int]


@dataclass(frozen=True)
class MethodRecord:
    """Forecast statistics and metrics of one method at one Horizon.

    ``location`` None means pooled. ``method`` is a candidate name or one of
    ``BASELINE_NAMES``. Primary metrics must be None when ``invalid_count`` > 0
    (the writer enforces it); ``diagnostic`` then holds the metrics over origins
    with a finite forecast.
    """

    method: str
    horizon: int
    location: Optional[str]
    n_origins: int
    forecast_count: int
    invalid_count: int
    clipped_count: int
    clipped_percentage: float
    raw_below_min: int
    raw_above_max: int
    raw_min: Optional[float]
    raw_max: Optional[float]
    mae: Optional[float]
    rmse: Optional[float]
    category_accuracy: Optional[float]
    recall_above_100: Optional[float]
    events_above_100: int
    diagnostic: Optional[Mapping[str, Any]] = None


@dataclass(frozen=True)
class IntervalRecord:
    """Bootstrap interval of the relative MAE reduction versus persistence."""

    method: str
    horizon: int
    location: Optional[str]  # None = pooled
    point: float
    ci_low: float
    ci_high: float
    seed: int
    resamples: int
    block_days: int
    numpy_version: str


@dataclass(frozen=True)
class LocationWinRecord:
    candidate: str
    location: str
    eligible: bool
    persistence_mae_3h: Optional[float]
    candidate_mae_3h: Optional[float]
    relative_reduction: Optional[float]
    location_win: bool
    candidate_invalid_count: int = 0


@dataclass(frozen=True)
class CandidateDevelopResult:
    """One registered candidate on the Validation_Period only."""

    name: str
    records: tuple  # MethodRecord, method == name
    intervals: tuple = ()  # IntervalRecord, method == name
    location_wins: tuple = ()  # LocationWinRecord, candidate == name
    location_win_count: Optional[int] = None


@dataclass(frozen=True)
class DevelopReportData:
    provenance: Provenance
    periods: PeriodBounds
    accounting: tuple  # OriginAccountingRecord, validation (or train) only
    eligible_locations: tuple
    candidates: tuple  # CandidateDevelopResult, every registered candidate
    baselines: tuple  # MethodRecord for persistence and climatology
    selected_candidate: Optional[str] = None
    selection_note: str = ""


@dataclass(frozen=True)
class TestReportData:
    """Test-stage results. Only ONE candidate name exists here by construction."""

    __test__ = False  # not a pytest class

    provenance: Provenance
    periods: PeriodBounds
    accounting: tuple  # OriginAccountingRecord, period "test"
    eligible_locations: tuple
    selected_candidate: str
    selected_records: tuple  # MethodRecord, method == selected_candidate
    baseline_records: tuple  # MethodRecord, method in BASELINE_NAMES
    intervals: tuple  # IntervalRecord, method == selected_candidate
    location_wins: tuple  # LocationWinRecord, candidate == selected_candidate
    gate: Any  # phase_d.gate.GateResult
    location_win_count: Optional[int] = None


# ------------------------------------------------------------------ builders
def environment_versions() -> tuple:
    """(python_version, numpy_version, pandas_version or None)."""
    try:
        pandas_version = metadata.version("pandas")
    except metadata.PackageNotFoundError:
        pandas_version = None
    return sys.version.split()[0], np.__version__, pandas_version


def _iso(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def period_bounds_from_spec(spec: Any) -> PeriodBounds:
    """Build ``PeriodBounds`` from a ``phase_d.splits.SplitSpec``."""
    return PeriodBounds(
        _iso(spec.train.start), _iso(spec.train.end),
        _iso(spec.validation.start), _iso(spec.validation.end),
        _iso(spec.test.start), _iso(spec.test.end),
        int(spec.embargo_hours),
    )


def accounting_record(location: str, period: str, horizon: int, accounting: Any) -> OriginAccountingRecord:
    """Build a record from a ``phase_d.splits.OriginAccounting``."""
    return OriginAccountingRecord(
        location, period, int(horizon), int(accounting.possible), int(accounting.final),
        {str(k): int(v) for k, v in dict(accounting.excluded_by_reason).items()},
    )


def _metric_dict(v: Any) -> Optional[dict]:
    if v is None:
        return None
    return {
        "n_origins": int(v.n_origins), "mae": v.mae, "rmse": v.rmse,
        "category_accuracy": v.category_accuracy,
        "recall_above_100": v.recall_above_100,
        "events_above_100": int(v.events_above_100), "diagnostic": True,
    }


def method_record(method: str, horizon: int, location: Optional[str],
                  forecast: Any, metrics: Any) -> MethodRecord:
    """Build a record from a ``ForecastResult`` and a ``MethodMetrics`` /
    ``PooledMetrics``. For a pooled record pass the summed forecast statistics
    through ``forecast`` (any object with the ForecastResult counters)."""
    return MethodRecord(
        method, int(horizon), location, int(metrics.n_origins),
        int(forecast.total_count), int(forecast.invalid_count),
        int(forecast.clipped_count), float(forecast.clipped_percentage),
        int(forecast.raw_below_min), int(forecast.raw_above_max),
        float(forecast.raw_min), float(forecast.raw_max),
        metrics.mae, metrics.rmse, metrics.category_accuracy, metrics.recall_above_100,
        int(metrics.events_above_100), _metric_dict(metrics.diagnostic),
    )


def interval_records(method: str, horizon: int, result: Any) -> tuple:
    """Pooled record first, then one per location (sorted), from a ``BootstrapResult``."""
    def one(loc, est):
        return IntervalRecord(method, int(horizon), loc, est.point, est.ci_low, est.ci_high,
                              int(result.seed), int(result.resamples), int(result.block_days),
                              str(result.numpy_version))
    out = [one(None, result.pooled)]
    out += [one(k, result.per_location[k]) for k in sorted(result.per_location)]
    return tuple(out)


def location_win_records(candidate: str, rows: Iterable[Any]) -> tuple:
    """Convert ``phase_d.metrics.LocationRow`` objects (one per location)."""
    return tuple(
        LocationWinRecord(candidate, r.location, bool(r.eligible), r.persistence_mae_3h,
                          r.candidate_mae_3h, r.relative_reduction, bool(r.location_win),
                          int(r.candidate_invalid_count))
        for r in rows
    )


# ------------------------------------------------------------- serialisation
def _clean(obj: Any) -> Any:
    """JSON-safe copy: dataclasses and enums unwrapped, numpy scalars converted,
    NaN and infinity written as None, tuples as lists."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: _clean(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, Enum):
        return _clean(obj.value)
    if isinstance(obj, Mapping):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        items = sorted(obj, key=str) if isinstance(obj, (set, frozenset)) else obj
        return [_clean(v) for v in items]
    if isinstance(obj, np.ndarray):
        return [_clean(v) for v in obj.tolist()]
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if isinstance(obj, (np.integer, int)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return f if math.isfinite(f) else None
    if obj is None or isinstance(obj, str):
        return obj
    return str(obj)


def _dumps(payload: Any) -> str:
    return json.dumps(_clean(payload), sort_keys=True, indent=2, allow_nan=False) + "\n"


def _normalise_record(r: MethodRecord) -> dict:
    """Record as a dict; primary metrics forced to None when forecasts are invalid."""
    d = _clean(r)
    if r.invalid_count > 0:
        for k in _PRIMARY:
            d[k] = None
        if d.get("diagnostic") is not None:
            d["diagnostic"]["diagnostic"] = True
    else:
        d["diagnostic"] = None
    return d


def _check_periods(records: Iterable[Any], allowed: tuple, what: str) -> None:
    for r in records:
        if r.period not in allowed:
            raise ValueError(f"{what}: period {r.period!r} is not allowed here (allowed: {allowed})")


def _provenance_dict(p: Provenance) -> dict:
    d = _clean(p)
    d["candidate_config_sha256"] = {k: d["candidate_config_sha256"][k]
                                    for k in sorted(d["candidate_config_sha256"])}
    return d


# ------------------------------------------------------------------- markdown
def _f(v: Any, digits: int = 4) -> str:
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "n/a"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, int):
        return str(v)
    return f"{v:.{digits}f}"


def _table(header: list, rows: list) -> list:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join(["---"] * len(header)) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    out.append("")
    return out


def _method_order(records: list, order: list) -> list:
    rank = {m: i for i, m in enumerate(order)}
    return sorted(records, key=lambda r: (rank.get(r["method"], len(rank)), r["method"],
                                          r["horizon"], r["location"] or ""))


def _metric_cell(r: dict, key: str) -> str:
    if r["invalid_count"] > 0:
        return "n/a (invalid)"
    return _f(r[key])


def _markdown(title: str, stage: str, prov: dict, periods: dict, accounting: list,
              eligible: list, records: list, method_order: list, intervals: list,
              wins: list, extra: list) -> str:
    lines = [f"# Phase D-A {title}", "",
             "## Clipping summary (pooled over Eligible_Locations)", ""]
    pooled = [r for r in _method_order(records, method_order) if r["location"] is None]
    lines += _table(
        ["Method", "Horizon", "Forecasts", "Invalid", "Clipped", "Clipped %"],
        [[r["method"], f'{r["horizon"]}h', r["forecast_count"], r["invalid_count"],
          r["clipped_count"], _f(r["clipped_percentage"], 2)] for r in pooled])
    lines += ["## Provenance", ""]
    for k in ("commit_hash", "freeze_commit_hash", "python_version", "numpy_version",
              "pandas_version", "dataset_identifier", "dataset_sha256",
              "preregistration_sha256", "manifest_sha256"):
        if k == "freeze_commit_hash" and stage != "test":
            continue
        v = prov[k]
        lines.append(f"- {k}: {'null' if v is None else v}")
    for name, h in prov["candidate_config_sha256"].items():
        lines.append(f"- candidate_config_sha256[{name}]: {h}")
    lines += ["", "## Period boundaries", ""]
    for k in ("train_start", "train_end", "validation_start", "validation_end",
              "test_start", "test_end", "embargo_hours"):
        lines.append(f"- {k}: {periods[k]}")
    lines += ["", "## Eligible_Locations", ""]
    lines += [f"- {loc}" for loc in eligible] or ["- none"]
    lines += ["", "## Origin accounting", ""]
    lines += _table(
        ["Location", "Period", "Horizon", "Possible", "Final", "Excluded by reason"],
        [[a["location"], a["period"], f'{a["horizon"]}h', a["possible"], a["final"],
          ", ".join(f"{k}={v}" for k, v in sorted(a["excluded_by_reason"].items())) or "-"]
         for a in accounting])
    horizons = sorted({r["horizon"] for r in records})
    for h in horizons:
        lines += [f"## Horizon {h}h: pooled metrics", ""]
        rows = [r for r in _method_order(records, method_order)
                if r["horizon"] == h and r["location"] is None]
        lines += _table(
            ["Method", "Origins", "MAE", "RMSE", "Category accuracy", "Recall >100",
             "Events >100", "Invalid", "Raw <0", "Raw >500", "Lowest raw", "Highest raw"],
            [[r["method"], r["n_origins"], _metric_cell(r, "mae"), _metric_cell(r, "rmse"),
              _metric_cell(r, "category_accuracy"), _metric_cell(r, "recall_above_100"),
              r["events_above_100"], r["invalid_count"], r["raw_below_min"],
              r["raw_above_max"], _f(r["raw_min"]), _f(r["raw_max"])] for r in rows])
        diag = [r for r in rows if r["diagnostic"] is not None]
        if diag:
            lines += [f"### Horizon {h}h: diagnostic (finite-forecast origins only, not primary metrics)", ""]
            lines += _table(
                ["Method", "Origins", "MAE", "RMSE", "Category accuracy", "Recall >100"],
                [[r["method"], r["diagnostic"]["n_origins"], _f(r["diagnostic"]["mae"]),
                  _f(r["diagnostic"]["rmse"]), _f(r["diagnostic"]["category_accuracy"]),
                  _f(r["diagnostic"]["recall_above_100"])] for r in diag])
        per_loc = [r for r in _method_order(records, method_order)
                   if r["horizon"] == h and r["location"] is not None]
        if per_loc:
            lines += [f"## Horizon {h}h: per location", ""]
            lines += _table(
                ["Location", "Method", "Origins", "MAE", "RMSE", "Category accuracy",
                 "Recall >100", "Events >100", "Invalid", "Clipped", "Clipped %"],
                [[r["location"], r["method"], r["n_origins"], _metric_cell(r, "mae"),
                  _metric_cell(r, "rmse"), _metric_cell(r, "category_accuracy"),
                  _metric_cell(r, "recall_above_100"), r["events_above_100"],
                  r["invalid_count"], r["clipped_count"], _f(r["clipped_percentage"], 2)]
                 for r in sorted(per_loc, key=lambda r: (r["location"], r["method"]))])
    lines += ["## Bootstrap intervals (relative MAE reduction versus persistence)", ""]
    lines += _table(
        ["Method", "Horizon", "Location", "Point", "CI low", "CI high", "Seed",
         "Resamples", "Block days", "NumPy"],
        [[i["method"], f'{i["horizon"]}h', i["location"] or "pooled", _f(i["point"]),
          _f(i["ci_low"]), _f(i["ci_high"]), i["seed"], i["resamples"], i["block_days"],
          i["numpy_version"]] for i in intervals])
    lines += ["## Location_Win table (3-hour MAE)", ""]
    lines += _table(
        ["Candidate", "Location", "Eligible", "Persistence MAE", "Candidate MAE",
         "Relative reduction", "Location_Win", "Invalid"],
        [[w["candidate"], w["location"], _f(w["eligible"]), _f(w["persistence_mae_3h"]),
          _f(w["candidate_mae_3h"]), _f(w["relative_reduction"]), _f(w["location_win"]),
          w["candidate_invalid_count"]] for w in wins])
    lines += extra
    return "\n".join(lines).rstrip("\n") + "\n"


def _write(out_dir: Any, stem: str, payload: dict, md: str) -> tuple:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path, md_path = out / f"{stem}.json", out / f"{stem}.md"
    json_path.write_text(_dumps(payload), encoding="utf-8", newline="\n")
    md_path.write_text(md, encoding="utf-8", newline="\n")
    return json_path, md_path


# -------------------------------------------------------------------- develop
def write_develop_report(out_dir: Any, data: DevelopReportData) -> tuple:
    """Write ``develop.json`` and ``develop.md`` into ``out_dir``.

    Lists every candidate on the Validation_Period only. Raises ``ValueError``
    if any origin accounting entry is for the Test_Period.
    """
    _check_periods(data.accounting, ("train", "validation"), "develop report")
    names = [c.name for c in data.candidates]
    if len(set(names)) != len(names):
        raise ValueError("develop report: duplicate candidate names")
    for c in data.candidates:
        for r in (*c.records, *c.intervals):
            if r.method != c.name:
                raise ValueError(f"candidate {c.name!r} holds a record for {r.method!r}")
        for w in c.location_wins:
            if w.candidate != c.name:
                raise ValueError(f"candidate {c.name!r} holds a Location_Win row for {w.candidate!r}")
    for b in data.baselines:
        if b.method not in BASELINE_NAMES:
            raise ValueError(f"baselines may only be {BASELINE_NAMES}, got {b.method!r}")
    if data.selected_candidate is not None and data.selected_candidate not in names:
        raise ValueError(f"selected candidate {data.selected_candidate!r} is not registered")
    if set(data.provenance.candidate_config_sha256) != set(names):
        raise ValueError("candidate_config_sha256 must cover exactly the registered candidates")

    records = [_normalise_record(r) for c in data.candidates for r in c.records]
    records += [_normalise_record(r) for r in data.baselines]
    intervals = [_clean(i) for c in data.candidates for i in c.intervals]
    wins = [_clean(w) for c in data.candidates for w in c.location_wins]
    accounting = [_clean(a) for a in data.accounting]
    prov, periods = _provenance_dict(data.provenance), _clean(data.periods)
    eligible = sorted(str(x) for x in data.eligible_locations)

    payload = {
        "stage": "develop",
        "evaluated_period": "validation",
        "provenance": prov,
        "periods": periods,
        "origin_accounting": accounting,
        "eligible_locations": eligible,
        "selected_candidate": data.selected_candidate,
        "selection_note": data.selection_note,
        "candidates": {
            c.name: {
                "records": [_normalise_record(r) for r in c.records],
                "intervals": [_clean(i) for i in c.intervals],
                "location_wins": [_clean(w) for w in c.location_wins],
                "location_win_count": c.location_win_count,
            } for c in sorted(data.candidates, key=lambda c: c.name)
        },
        "baselines": [_normalise_record(r) for r in data.baselines],
    }
    extra = ["## Selection", "",
             f"- selected_candidate: {data.selected_candidate or 'none'}",
             f"- note: {data.selection_note or '-'}", ""]
    md = _markdown("develop report (Validation_Period only)", "develop", prov, periods,
                   accounting, eligible, records, names + list(BASELINE_NAMES),
                   intervals, wins, extra)
    return _write(out_dir, "develop", payload, md)


# ----------------------------------------------------------------------- test
def write_test_report(out_dir: Any, data: TestReportData) -> tuple:
    """Write ``test.json`` and ``test.md`` into ``out_dir``.

    Raises ``ValueError`` if any record, interval, Location_Win row or
    configuration hash names a candidate other than ``data.selected_candidate``,
    or if a baseline record names anything but persistence or climatology.
    """
    sel = data.selected_candidate
    for r in (*data.selected_records, *data.intervals):
        if r.method != sel:
            raise ValueError(f"test report may only hold the Selected_Candidate {sel!r}, got {r.method!r}")
    for w in data.location_wins:
        if w.candidate != sel:
            raise ValueError(f"test report may only hold the Selected_Candidate {sel!r}, got {w.candidate!r}")
    for b in data.baseline_records:
        if b.method not in BASELINE_NAMES:
            raise ValueError(f"test report baselines may only be {BASELINE_NAMES}, got {b.method!r}")
    if sel in BASELINE_NAMES:
        raise ValueError("the Selected_Candidate cannot be named like a baseline")
    if set(data.provenance.candidate_config_sha256) - {sel}:
        raise ValueError("candidate_config_sha256 may only contain the Selected_Candidate")
    _check_periods(data.accounting, ("test",), "test report")

    gate = data.gate
    gate_dict = {
        "outcome": _clean(gate.outcome),
        "data_checks": [_clean(c) for c in gate.data_checks],
        "rule_checks": [_clean(c) for c in gate.rule_checks],
    }
    records = [_normalise_record(r) for r in (*data.selected_records, *data.baseline_records)]
    intervals = [_clean(i) for i in data.intervals]
    wins = [_clean(w) for w in data.location_wins]
    accounting = [_clean(a) for a in data.accounting]
    prov, periods = _provenance_dict(data.provenance), _clean(data.periods)
    eligible = sorted(str(x) for x in data.eligible_locations)

    payload = {
        "stage": "test",
        "evaluated_period": "test",
        "provenance": prov,
        "periods": periods,
        "origin_accounting": accounting,
        "eligible_locations": eligible,
        "selected_candidate": sel,
        "records": records,
        "intervals": intervals,
        "location_wins": wins,
        "location_win_count": data.location_win_count,
        "gate": gate_dict,
    }
    extra = ["## Decision_Gate", "", f"- outcome: {gate_dict['outcome']}", ""]
    for label, key in (("Data checks", "data_checks"), ("Rule checks", "rule_checks")):
        extra += [f"### {label}", ""]
        extra += _table(["Check", "Required", "Observed", "Passed"],
                        [[c["name"], c["required"], c["observed"], _f(c["passed"])]
                         for c in gate_dict[key]])
    md = _markdown("test report (Selected_Candidate and baselines only)", "test", prov,
                   periods, accounting, eligible, records,
                   [sel] + list(BASELINE_NAMES), intervals, wins, extra)
    return _write(out_dir, "test", payload, md)
