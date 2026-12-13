"""Command line entry point of the Phase D-A evaluation (develop and test stages).

    python -m phase_d.run --stage develop --dataset <file> [--prereg ...] [--out-dir ...]
                          [--freeze ...] [--manifest ...] [--candidates-dir ...] [--repo-root ...]
    python -m phase_d.run --stage test    --dataset <file> [same options]

Exactly one ``--stage`` per invocation. A missing stage, an unknown stage
(including a comma list), or a repeated/both stage is rejected before any file
is read. There is no option to choose a candidate.

Common preamble (both stages, in this order; each failure stops the run with a
message naming the failing file or hash, before the next step):
    1. read the raw pre-registration JSON and require ``dataset.review_approved``
       to be exactly true, else stop with ``no Approved_Dataset exists``;
    2. ``load_preregistration(path)`` in its default (strict) mode;
    3. ``assert_dataset_outside_repo(dataset)``;
    4. sha256 of the dataset file (bytes only, nothing parsed) equals the
       pre-registration and the manifest value, else ``dataset hash mismatch``;
    5. ``dataset.check_manifest(manifest)``.

DEVELOP stage guard order (``run_develop``; all before any data is parsed or any
model is fit): preamble 1-5; ``assert_committed`` on the pre-registration, EVERY
candidate configuration named in the pre-registration and the manifest (a
missing, untracked or modified file stops the run; freeze.json is not required
because it does not exist yet); refusal if freeze.json already exists. Only then
are candidate configurations loaded and the dataset parsed.

DEVELOP stage: uses ``SealedPeriods.train()`` and ``SealedPeriods.validation()``
only. It fits every registered candidate (alpha tuned on the Validation_Period),
applies ``select_candidate`` to Validation_Period results only, writes the
develop report and ``freeze.json``. It never unseals the Test_Period, never
issues the test-stage token and never computes a Test_Period metric. It refuses
to overwrite an existing ``freeze.json``.

TEST stage: all guards run before any Test_Period value is read and before the
token is issued (order in ``run_test``): preamble 1-5; the protected files exist
(pre-registration, every registered candidate configuration, manifest,
freeze.json); ``assert_committed`` on all of them including freeze.json;
``load_freeze``; the selected candidate is in the registered list; sha256 of the
pre-registration, every candidate configuration and the manifest equals the
freeze value (freeze.json is checked through Git only and records no hash of
itself); the dataset sha256 equals the freeze value; the selected candidate's
configuration ``name`` equals the frozen name; re-applying ``select_candidate``
to the frozen validation results returns the same name; the commit hash of
freeze.json is recorded. Only then it loads the data, issues the token, builds
the test Common_Origin_Sets, fixes the Eligible_Location list from origin
accounting alone, refits ONLY the selected candidate on Train_Period data with
the frozen alpha, scores it with persistence and climatology on the same
origins, bootstraps, evaluates the gate and writes the test report. No other
candidate is trained or scored. Exit code 0 on success (PASS, FAIL and
INCONCLUSIVE alike), 2 for refusals and errors.

Limitations:
    * Ground truth is computed per period slice (train and validation, or train
      and test, separately). Rolling windows (computed truth) and AQI lag values
      cannot reach back into the previous period slice, so the first hours of a
      period can carry extra exclusions (``ground_truth_missing`` or
      ``feature_missing:us_aqi``). This follows from sealing the periods.
    * ``test_period_days`` is the number of whole days in the inclusive hourly
      range of the Test_Period: floor((hours from first to last hour + 1) / 24).
    * Selection pools ALL locations; eligibility is a Test_Period concept.
    * A candidate whose every alpha produces non-finite validation predictions
      stops the develop run with an error instead of being ranked.
    * Both stages require the pre-registration, candidate configurations and
      manifest to be tracked and unmodified; only the test stage also requires
      freeze.json.

Standard library and NumPy only. No system-time access, no process-variable
reads: every option is a command-line argument.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

import numpy as np

from phase_d import aqi_tables
from phase_d.aqi_tables import AqiTable
from phase_d.baselines import fit_climatology, persistence
from phase_d.bootstrap import LocationErrors, paired_block_bootstrap
from phase_d.config import (
    FREEZE_PATH,
    HORIZONS,
    MANIFEST_PATH,
    PREREGISTRATION_PATH,
    CandidateConfig,
    Preregistration,
    load_candidate,
    load_freeze,
    load_preregistration,
)
from phase_d.dataset import check_manifest, load_observations
from phase_d.errors import (
    BaselineError,
    DatasetError,
    PreregistrationError,
    SealedAccessError,
    SplitError,
)
from phase_d.features import build_features, build_targets, lookup
from phase_d.forecasts import ForecastResult, finalize_forecast
from phase_d.gate import SelectedCandidateMetrics, evaluate_gate
from phase_d.metrics import (
    MethodMetrics,
    count_location_wins,
    evaluate_method,
    location_table,
    pool,
    pooled_relative_mae_reduction,
)
from phase_d.models import HorizonData, fit_candidate, fit_ridge
from phase_d.report import (
    CandidateDevelopResult,
    DevelopReportData,
    Provenance,
    TestReportData,
    accounting_record,
    interval_records,
    location_win_records,
    method_record,
    period_bounds_from_spec,
    write_develop_report,
    write_test_report,
)
from phase_d.repo_state import (
    DEFAULT_REPO_ROOT,
    assert_committed,
    assert_dataset_outside_repo,
    assert_hash,
    file_sha256,
    git_commit,
)
from phase_d.selection import CandidateValidation, select_candidate
from phase_d.splits import (
    SealedPeriods,
    assert_no_leakage,
    build_common_origins,
    common_feature_fields,
    eligible_locations,
    issue_test_stage_token,
    split_spec_from_config,
    validate_split,
)
from phase_d.truth import TruthMethod, ground_truth_aqi

__all__ = ["main", "run_develop", "run_test"]

STAGES = ("develop", "test")
DEFAULT_CANDIDATES_DIR = "phase_d/candidates"
DEFAULT_OUT_DIR = "phase_d/results"
EXIT_OK = 0
EXIT_REFUSED = 2

GitRunner = Callable[[Sequence[str], Path], "tuple[int, str]"]

# Errors that are reported as a refusal (exit code 2). Anything else is a bug
# and propagates.
_REFUSALS = (
    PreregistrationError,
    DatasetError,
    SplitError,
    BaselineError,
    SealedAccessError,
    ValueError,
    KeyError,
    OSError,
)


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Paths:
    dataset: Path
    prereg: Path
    out_dir: Path
    freeze: Path
    manifest: Path
    candidates_dir: Path
    repo_root: Path


def _abs(path: Any) -> Path:
    p = Path(path)
    return p if p.is_absolute() else Path.cwd() / p


def _resolve_paths(dataset, prereg, out_dir, freeze, manifest, candidates_dir, repo_root) -> _Paths:
    root = _abs(repo_root) if repo_root is not None else Path(DEFAULT_REPO_ROOT)

    def pick(value, default: str) -> Path:
        return _abs(value) if value is not None else root / default

    return _Paths(
        dataset=_abs(dataset),
        prereg=pick(prereg, PREREGISTRATION_PATH),
        out_dir=pick(out_dir, DEFAULT_OUT_DIR),
        freeze=pick(freeze, FREEZE_PATH),
        manifest=pick(manifest, MANIFEST_PATH),
        candidates_dir=pick(candidates_dir, DEFAULT_CANDIDATES_DIR),
        repo_root=root,
    )


# ---------------------------------------------------------------------------
# Common preamble
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Pre:
    prereg: Preregistration
    manifest: Mapping[str, Any]
    dataset_sha256: str


def _peek_review_approved(path: Path) -> None:
    """Step 1: stop unless dataset.review_approved is exactly true in the raw JSON."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PreregistrationError(
            f"pre-registration file cannot be read: {path} ({exc.__class__.__name__})"
        ) from exc
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise PreregistrationError(f"pre-registration is not valid JSON: {path}") from exc
    block = raw.get("dataset") if isinstance(raw, dict) else None
    approved = block.get("review_approved") if isinstance(block, dict) else None
    if approved is not True:
        raise PreregistrationError("no Approved_Dataset exists")


def _manifest_sha256(path: Path) -> str:
    if not path.is_file():
        raise DatasetError(f"manifest file not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise DatasetError(f"manifest {path} is not valid JSON") from exc
    value = raw.get("sha256") if isinstance(raw, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise DatasetError(f"manifest {path} has no sha256 value")
    return value.strip().lower()


def _check_dataset_hashes(dataset: Path, prereg: Preregistration, paths: _Paths) -> str:
    """Step 4: compare the dataset file bytes with the pre-registration and manifest."""
    if not dataset.is_file():
        raise DatasetError(f"dataset file not found: {dataset}")
    actual = file_sha256(dataset)
    if actual != prereg.dataset.sha256:
        raise DatasetError(
            f"dataset hash mismatch: {dataset} has sha256 {actual} but "
            f"{paths.prereg} dataset.sha256 is {prereg.dataset.sha256}"
        )
    recorded = _manifest_sha256(paths.manifest)
    if actual != recorded:
        raise DatasetError(
            f"dataset hash mismatch: {dataset} has sha256 {actual} but "
            f"manifest {paths.manifest} sha256 is {recorded}"
        )
    return actual


def _preamble(paths: _Paths, runner: Optional[GitRunner]) -> _Pre:
    _peek_review_approved(paths.prereg)  # 1
    prereg = load_preregistration(paths.prereg)  # 2 (default mode)
    assert_dataset_outside_repo(paths.dataset, paths.repo_root, runner)  # 3
    sha = _check_dataset_hashes(paths.dataset, prereg, paths)  # 4
    manifest = check_manifest(paths.manifest)  # 5
    return _Pre(prereg, manifest, sha)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Registered:
    name: str
    cfg: CandidateConfig
    path: Path
    sha256: str


def _candidate_path(paths: _Paths, name: str) -> Path:
    return paths.candidates_dir / f"{name}.json"


def _load_registered(prereg: Preregistration, paths: _Paths, *, check_names: bool) -> list:
    out = []
    for name in prereg.candidates:
        path = _candidate_path(paths, name)
        if not path.is_file():
            raise PreregistrationError(f"candidate configuration is missing: {path}")
        cfg = load_candidate(path)
        if check_names and cfg.name != name:
            raise PreregistrationError(
                f"candidate configuration {path} has name {cfg.name!r}, expected {name!r}"
            )
        out.append(_Registered(name, cfg, path, file_sha256(path)))
    return out


def _union_lags(cfgs: Sequence[CandidateConfig]) -> tuple:
    lags = sorted({int(lag) for c in cfgs for lag in c.us_aqi_lags_hours})
    return tuple(lags) if lags else (0,)


def _truth_method(prereg: Preregistration) -> TruthMethod:
    gt = prereg.ground_truth
    if gt.method == "published_value":
        return TruthMethod("published_value")
    table = None
    for value in vars(aqi_tables).values():
        if isinstance(value, AqiTable) and value.version == gt.table_version:
            table = value
            break
    if table is None:
        raise PreregistrationError(
            f"no AQI table with version {gt.table_version!r} exists in phase_d.aqi_tables"
        )
    averaging = dict(gt.averaging) or dict(table.averaging_hours)
    try:
        return TruthMethod("computed", table, averaging, dict(gt.min_valid_hours))
    except ValueError as exc:
        raise PreregistrationError(f"ground_truth settings are invalid: {exc}") from exc


def _load_series(paths: _Paths, prereg: Preregistration, required_fields: Sequence[str]) -> dict:
    series = load_observations(paths.dataset, prereg.dataset.sha256)
    if not series:
        raise DatasetError(f"dataset contains no locations: {paths.dataset}")
    missing = sorted(
        f for f in required_fields if any(f not in s.values for s in series.values())
    )
    if missing:
        raise DatasetError(f"dataset {paths.dataset} lacks required column(s): {missing}")
    return series


def _truth_for(slices: Mapping[str, Any], method: TruthMethod) -> dict:
    return {loc: ground_truth_aqi(s, method) for loc, s in slices.items()}


def _origins_for(slices, truth, period, fields, lags, reason_order) -> dict:
    """{horizon: {location: OriginAccounting}} for one period slice."""
    return {
        h: {
            loc: build_common_origins(
                slices[loc], truth[loc], period, h, fields, lags, reason_order
            )
            for loc in sorted(slices)
        }
        for h in HORIZONS
    }


def _require_origins(acc_by_h: Mapping[int, Mapping[str, Any]], label: str) -> None:
    for h in HORIZONS:
        if sum(a.final for a in acc_by_h[h].values()) == 0:
            raise SplitError(f"no common origins in the {label} period at the {h}-hour horizon")


def _all_origins(acc_by_h: Mapping[int, Mapping[str, Any]]) -> np.ndarray:
    parts = [a.origins for per in acc_by_h.values() for a in per.values()]
    if not parts:
        return np.array([], dtype="datetime64[h]")
    return np.unique(np.concatenate(parts))


def _truth_at(series, truth: np.ndarray, origins: np.ndarray, horizon: int) -> np.ndarray:
    pos = lookup(series.times, origins, horizon)
    out = np.full(len(origins), np.nan, dtype=np.float64)
    ok = pos >= 0
    out[ok] = np.asarray(truth, dtype=np.float64)[pos[ok]]
    return out


def _horizon_data(slices, truth, acc_for_h, cfg: CandidateConfig, h: int):
    """Concatenate features and delta targets across locations for one Horizon."""
    xs, ys, ps, names = [], [], [], None
    for loc in sorted(slices):
        origins = acc_for_h[loc].origins
        fm = build_features(slices[loc], origins, cfg)
        y, pers = build_targets(truth[loc], slices[loc], origins, h, cfg.target_mode)
        names = fm.names if names is None else names
        xs.append(fm.X)
        ys.append(y)
        ps.append(pers)
    data = HorizonData(
        X=np.concatenate(xs, axis=0),
        y=np.concatenate(ys, axis=0),
        persistence=np.concatenate(ps, axis=0),
    )
    return data, names


@dataclass(frozen=True)
class _Eval:
    forecast: ForecastResult
    metrics: MethodMetrics
    abs_errors: np.ndarray  # NaN where the forecast is invalid


def _evaluate(y_true: np.ndarray, raw: np.ndarray, prereg: Preregistration) -> _Eval:
    fr = finalize_forecast(raw, prereg.clipping.min, prereg.clipping.max)
    return _Eval(fr, evaluate_method(y_true, fr.values), np.abs(y_true - fr.values))


@dataclass(frozen=True)
class _PooledForecast:
    """Summed forecast statistics, with the counters report.method_record reads."""

    total_count: int
    invalid_count: int
    clipped_count: int
    raw_below_min: int
    raw_above_max: int
    raw_min: float
    raw_max: float

    @property
    def clipped_percentage(self) -> float:
        return 0.0 if self.total_count == 0 else self.clipped_count / self.total_count * 100.0


def _pooled_forecast(forecasts: Sequence[ForecastResult]) -> _PooledForecast:
    lows = [f.raw_min for f in forecasts if np.isfinite(f.raw_min)]
    highs = [f.raw_max for f in forecasts if np.isfinite(f.raw_max)]
    return _PooledForecast(
        total_count=sum(f.total_count for f in forecasts),
        invalid_count=sum(f.invalid_count for f in forecasts),
        clipped_count=sum(f.clipped_count for f in forecasts),
        raw_below_min=sum(f.raw_below_min for f in forecasts),
        raw_above_max=sum(f.raw_above_max for f in forecasts),
        raw_min=min(lows) if lows else float("nan"),
        raw_max=max(highs) if highs else float("nan"),
    )


def _pooled(per_loc: Mapping[str, _Eval], locations: Sequence[str]):
    return pool({loc: e.metrics for loc, e in per_loc.items()}, locations)


def _method_records(method: str, evals: Mapping[int, Mapping[str, _Eval]], pooled_locs) -> tuple:
    """Per-location records, then the pooled record, for each Horizon."""
    out = []
    for h in HORIZONS:
        per_loc = evals[h]
        for loc in sorted(per_loc):
            out.append(method_record(method, h, loc, per_loc[loc].forecast, per_loc[loc].metrics))
        stats = _pooled_forecast([per_loc[loc].forecast for loc in pooled_locs])
        out.append(method_record(method, h, None, stats, _pooled(per_loc, pooled_locs)))
    return tuple(out)


def _pandas_version() -> Optional[str]:
    try:
        return metadata.version("pandas")
    except metadata.PackageNotFoundError:
        return None


def _provenance(pre: _Pre, paths: _Paths, commit: str, candidate_hashes: Mapping[str, str],
                freeze_commit: Optional[str] = None) -> Provenance:
    return Provenance(
        commit_hash=commit,
        python_version=sys.version.split()[0],
        numpy_version=np.__version__,
        pandas_version=_pandas_version(),
        dataset_identifier=pre.prereg.dataset.id,
        dataset_sha256=pre.dataset_sha256,
        preregistration_sha256=file_sha256(paths.prereg),
        manifest_sha256=file_sha256(paths.manifest),
        candidate_config_sha256=dict(candidate_hashes),
        freeze_commit_hash=freeze_commit,
    )


def _json_text(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, indent=2, allow_nan=False) + "\n"


def _period_days(period) -> int:
    """Whole days in the inclusive hourly range of the period."""
    hours = int((period.last_hour() - period.first_hour()).total_seconds() // 3600) + 1
    return max(hours // 24, 0)


# ---------------------------------------------------------------------------
# DEVELOP stage
# ---------------------------------------------------------------------------


def run_develop(
    dataset,
    prereg=None,
    out_dir=None,
    freeze=None,
    manifest=None,
    candidates_dir=None,
    repo_root=None,
    runner: Optional[GitRunner] = None,
) -> dict:
    """Fit every registered candidate on Train_Period data, select one on
    Validation_Period results, write the develop report and the freeze file.

    Only the train and validation accessors of the sealed periods are used.
    Raises on any refusal; returns a summary dict on success.
    """
    paths = _resolve_paths(dataset, prereg, out_dir, freeze, manifest, candidates_dir, repo_root)
    pre = _preamble(paths, runner)
    prereg_cfg = pre.prereg

    # Requirement 9.1: the pre-registration, every registered candidate
    # configuration and the manifest must be tracked and unmodified before any
    # data is parsed or any model is fit. freeze.json does not exist yet.
    assert_committed(
        [
            paths.prereg,
            *(_candidate_path(paths, name) for name in prereg_cfg.candidates),
            paths.manifest,
        ],
        paths.repo_root,
        runner,
    )
    if paths.freeze.exists():
        raise PreregistrationError(
            f"freeze file already exists: {paths.freeze}; refusing to overwrite it"
        )

    registered = _load_registered(prereg_cfg, paths, check_names=True)
    cfgs = [r.cfg for r in registered]
    fields = common_feature_fields(cfgs)
    lags = _union_lags(cfgs)
    reason_order = prereg_cfg.origins.exclusion_reason_order
    clip_lo, clip_hi = prereg_cfg.clipping.min, prereg_cfg.clipping.max

    spec = split_spec_from_config(prereg_cfg.splits)
    validate_split(spec, prereg_cfg.horizons)
    method = _truth_method(prereg_cfg)

    series = _load_series(paths, prereg_cfg, fields)
    sealed = SealedPeriods(series, spec)
    train = sealed.train()
    val = sealed.validation()
    locs = sorted(train)

    truth_train = _truth_for(train, method)
    truth_val = _truth_for(val, method)
    acc_train = _origins_for(train, truth_train, spec.train, fields, lags, reason_order)
    acc_val = _origins_for(val, truth_val, spec.validation, fields, lags, reason_order)
    _require_origins(acc_train, "train")
    _require_origins(acc_val, "validation")
    for h in HORIZONS:
        assert_no_leakage(
            _all_origins({h: acc_train[h]}), _all_origins({h: acc_val[h]}),
            spec.test.start, spec.embargo_hours, (h,),
        )

    # Baselines on the Validation_Period. Climatology uses Train_Period truth only.
    clim = fit_climatology({loc: (train[loc].times, truth_train[loc]) for loc in locs})
    y_val = {
        h: {
            loc: _truth_at(val[loc], truth_val[loc], acc_val[h][loc].origins, h)
            for loc in locs
        }
        for h in HORIZONS
    }
    pers_eval = {h: {} for h in HORIZONS}
    clim_eval = {h: {} for h in HORIZONS}
    for h in HORIZONS:
        for loc in locs:
            origins = acc_val[h][loc].origins
            pers_eval[h][loc] = _evaluate(
                y_val[h][loc], persistence(val[loc], origins, h), prereg_cfg)
            clim_eval[h][loc] = _evaluate(
                y_val[h][loc], clim.predict(loc, origins, h), prereg_cfg)

    # Candidates: features, fit (alpha tuned on validation), validation forecasts.
    validation_for_selection: dict = {}
    candidate_results = []
    fitted_alpha: dict = {}
    for reg in registered:
        cfg = reg.cfg
        train_data, val_data, names = {}, {}, None
        for h in HORIZONS:
            train_data[h], names = _horizon_data(train, truth_train, acc_train[h], cfg, h)
            val_data[h], _ = _horizon_data(val, truth_val, acc_val[h], cfg, h)
        fit = fit_candidate(cfg, train_data, val_data, names, clip_min=clip_lo, clip_max=clip_hi)
        fitted_alpha[reg.name] = fit.tuned_alpha

        evals = {h: {} for h in HORIZONS}
        for h in HORIZONS:
            for loc in locs:
                origins = acc_val[h][loc].origins
                fm = build_features(val[loc], origins, cfg)
                raw = persistence(val[loc], origins, h) + fit.models[h].predict_delta(fm.X)
                evals[h][loc] = _evaluate(y_val[h][loc], raw, prereg_cfg)

        mae_by_h, invalid_total = {}, 0
        for h in HORIZONS:
            pm = _pooled(evals[h], locs)
            invalid_total += pm.invalid_count
            if pm.mae is not None:
                mae_by_h[h] = float(pm.mae)
            elif pm.diagnostic is not None and pm.diagnostic.mae is not None:
                mae_by_h[h] = float(pm.diagnostic.mae)
            else:
                mae_by_h[h] = float(clip_hi)  # worst possible error; ranks last anyway
        validation_for_selection[reg.name] = CandidateValidation(
            name=reg.name,
            feature_count=cfg.feature_count,
            mae_by_horizon=mae_by_h,
            invalid_count=invalid_total,
        )

        rows = location_table(
            {loc: (pers_eval[3][loc].metrics, evals[3][loc].metrics) for loc in locs}, ())
        candidate_results.append(
            CandidateDevelopResult(
                name=reg.name,
                records=_method_records(reg.name, evals, locs),
                location_wins=location_win_records(reg.name, rows),
            )
        )

    selected = select_candidate(validation_for_selection, prereg_cfg.selection)

    commit = git_commit(paths.repo_root, runner)
    accounting = tuple(
        accounting_record(loc, name, h, acc[h][loc])
        for name, acc in (("train", acc_train), ("validation", acc_val))
        for h in HORIZONS
        for loc in locs
    )
    hashes = {r.name: r.sha256 for r in registered}
    report = DevelopReportData(
        provenance=_provenance(pre, paths, commit, hashes),
        periods=period_bounds_from_spec(spec),
        accounting=accounting,
        eligible_locations=(),
        candidates=tuple(candidate_results),
        baselines=_method_records("persistence", pers_eval, locs)
        + _method_records("climatology", clim_eval, locs),
        selected_candidate=selected,
        selection_note=(
            "Selection used the Validation_Period only and ALL locations; pooled values "
            "in this report cover all locations because eligibility is a Test_Period concept."
        ),
    )
    report_paths = write_develop_report(paths.out_dir, report)

    freeze_payload = {
        "selected_candidate": selected,
        "preregistration_sha256": file_sha256(paths.prereg),
        "candidate_config_sha256": hashes,
        "manifest_sha256": file_sha256(paths.manifest),
        "dataset_sha256": pre.dataset_sha256,
        "tuned_alpha": {str(h): float(fitted_alpha[selected][h]) for h in HORIZONS},
        "validation_results": {
            name: {
                "feature_count": int(v.feature_count),
                "mae_by_horizon": {str(h): float(v.mae_by_horizon[h]) for h in HORIZONS},
                "mean_mae": float(sum(v.mae_by_horizon[h] for h in HORIZONS) / len(HORIZONS)),
                "invalid_count": int(v.invalid_count),
                "tuned_alpha": float(fitted_alpha[name][HORIZONS[0]]),
            }
            for name, v in validation_for_selection.items()
        },
        "develop_commit": commit,
    }
    paths.freeze.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(paths.freeze, "x", encoding="utf-8", newline="\n") as handle:
            handle.write(_json_text(freeze_payload))
    except FileExistsError as exc:
        raise PreregistrationError(
            f"freeze file already exists: {paths.freeze}; refusing to overwrite it"
        ) from exc
    try:
        load_freeze(paths.freeze)
    except PreregistrationError:
        paths.freeze.unlink()
        raise

    return {
        "stage": "develop",
        "selected_candidate": selected,
        "freeze_path": str(paths.freeze),
        "report_paths": tuple(str(p) for p in report_paths),
        "validation_results": validation_for_selection,
    }


# ---------------------------------------------------------------------------
# TEST stage
# ---------------------------------------------------------------------------


def _validation_from_freeze(name: str, res: Mapping[str, Any]) -> CandidateValidation:
    where = f"freeze.validation_results['{name}']"
    count, invalid, maes = res.get("feature_count"), res.get("invalid_count"), res.get("mae_by_horizon")
    if not isinstance(count, int) or isinstance(count, bool):
        raise PreregistrationError(f"{where}.feature_count must be an integer")
    if not isinstance(invalid, int) or isinstance(invalid, bool):
        raise PreregistrationError(f"{where}.invalid_count must be an integer")
    if not isinstance(maes, dict) or set(maes) != {str(h) for h in HORIZONS}:
        raise PreregistrationError(f"{where}.mae_by_horizon must have exactly the keys 1, 3, 6")
    return CandidateValidation(
        name=name,
        feature_count=count,
        mae_by_horizon={h: float(maes[str(h)]) for h in HORIZONS},
        invalid_count=invalid,
    )


def run_test(
    dataset,
    prereg=None,
    out_dir=None,
    freeze=None,
    manifest=None,
    candidates_dir=None,
    repo_root=None,
    runner: Optional[GitRunner] = None,
) -> dict:
    """Run the sealed test stage for the frozen Selected_Candidate.

    Every guard runs before the Test_Period is touched. Raises on any refusal;
    returns a summary dict (including the gate outcome) on success.
    """
    paths = _resolve_paths(dataset, prereg, out_dir, freeze, manifest, candidates_dir, repo_root)

    # (a) preamble steps 1-5
    pre = _preamble(paths, runner)
    prereg_cfg = pre.prereg
    cand_paths = {name: _candidate_path(paths, name) for name in prereg_cfg.candidates}

    # (b) every protected file exists
    protected = [paths.prereg, *cand_paths.values(), paths.manifest, paths.freeze]
    for path in protected:
        if not Path(path).is_file():
            raise PreregistrationError(f"protected file is missing: {path}")

    # (c) every protected file, freeze.json included, is tracked and unmodified
    assert_committed(protected, paths.repo_root, runner)

    # (d) freeze file, recorded hashes, dataset identity
    frz = load_freeze(paths.freeze)
    selected = frz.selected_candidate
    if selected not in prereg_cfg.candidates:
        raise PreregistrationError(
            f"selected candidate {selected!r} in {paths.freeze} is not in the "
            "pre-registration candidate list"
        )
    assert_hash(paths.prereg, frz.preregistration_sha256)
    recorded = frz.candidate_config_sha256
    for name, path in cand_paths.items():
        if name not in recorded:
            raise PreregistrationError(
                f"{paths.freeze} records no sha256 for candidate configuration {path}"
            )
        assert_hash(path, recorded[name])
    extra = sorted(set(recorded) - set(prereg_cfg.candidates))
    if extra:
        raise PreregistrationError(
            f"{paths.freeze} records candidate(s) {extra} that are not in the pre-registration"
        )
    assert_hash(paths.manifest, frz.manifest_sha256)
    if pre.dataset_sha256 != frz.dataset_sha256:
        raise DatasetError(
            f"dataset hash mismatch: {paths.dataset} has sha256 {pre.dataset_sha256} but "
            f"{paths.freeze} dataset_sha256 is {frz.dataset_sha256}"
        )

    # (e) selected-candidate identity
    sel_cfg = load_candidate(cand_paths[selected])
    if sel_cfg.name != selected:
        raise PreregistrationError(
            f"candidate configuration {cand_paths[selected]} has name {sel_cfg.name!r}, "
            f"but {paths.freeze} selects {selected!r}"
        )
    frozen_validation = {
        name: _validation_from_freeze(name, res) for name, res in frz.validation_results.items()
    }
    again = select_candidate(frozen_validation, prereg_cfg.selection)
    if again != selected:
        raise PreregistrationError(
            f"re-applying the selection rule to the validation results in {paths.freeze} "
            f"gives {again!r}, not the frozen {selected!r}"
        )

    # (f) commit hash of the frozen state, for the report (freeze.json is not hashed)
    freeze_commit = git_commit(paths.repo_root, runner)

    # Remaining non-data setup. Other candidate files are parsed only to build the
    # same Common_Origin_Set as the develop stage; none is fitted or scored.
    cfgs = [sel_cfg if n == selected else load_candidate(p) for n, p in cand_paths.items()]
    fields = common_feature_fields(cfgs)
    lags = _union_lags(cfgs)
    reason_order = prereg_cfg.origins.exclusion_reason_order
    spec = split_spec_from_config(prereg_cfg.splits)
    validate_split(spec, prereg_cfg.horizons)
    method = _truth_method(prereg_cfg)

    # ---- guards complete: only now may Test_Period data be read ----
    series = _load_series(paths, prereg_cfg, fields)
    sealed = SealedPeriods(series, spec)
    train = sealed.train()
    token = issue_test_stage_token()
    test = sealed.test(token)
    locs = sorted(train)

    truth_train = _truth_for(train, method)
    truth_test = _truth_for(test, method)
    acc_train = _origins_for(train, truth_train, spec.train, fields, lags, reason_order)
    acc_test = _origins_for(test, truth_test, spec.test, fields, lags, reason_order)
    _require_origins(acc_train, "train")
    for h in HORIZONS:
        assert_no_leakage(
            _all_origins({h: acc_train[h]}), np.array([], dtype="datetime64[h]"),
            spec.test.start, spec.embargo_hours, (h,),
        )

    # Eligible_Location list: fixed from origin accounting alone, before any forecast.
    eligible = eligible_locations(
        {loc: acc_test[3][loc] for loc in locs},
        prereg_cfg.data_requirements.eligible_location_days_min,
    )

    # Refit ONLY the selected candidate on Train_Period data with the frozen alpha.
    models, names = {}, None
    for h in HORIZONS:
        data, names = _horizon_data(train, truth_train, acc_train[h], sel_cfg, h)
        models[h] = fit_ridge(data.X, data.y, frz.tuned_alpha[h], names, h)
    clim = fit_climatology({loc: (train[loc].times, truth_train[loc]) for loc in locs})

    y_test, cand_eval, pers_eval, clim_eval = {}, {}, {}, {}
    for h in HORIZONS:
        y_test[h], cand_eval[h], pers_eval[h], clim_eval[h] = {}, {}, {}, {}
        for loc in locs:
            origins = acc_test[h][loc].origins
            y = _truth_at(test[loc], truth_test[loc], origins, h)
            y_test[h][loc] = y
            pers = persistence(test[loc], origins, h)
            fm = build_features(test[loc], origins, sel_cfg)
            cand_eval[h][loc] = _evaluate(y, pers + models[h].predict_delta(fm.X), prereg_cfg)
            pers_eval[h][loc] = _evaluate(y, pers, prereg_cfg)
            clim_eval[h][loc] = _evaluate(y, clim.predict(loc, origins, h), prereg_cfg)

    # Pooled statistics over the Eligible_Locations only.
    pooled = {
        key: {h: _pooled(ev[h], eligible) for h in HORIZONS}
        for key, ev in (("cand", cand_eval), ("pers", pers_eval), ("clim", clim_eval))
    }

    # Paired block bootstrap per Horizon over Eligible_Locations.
    boot, intervals = {}, []
    for h in HORIZONS:
        boot[h] = None
        if not eligible or any(cand_eval[h][loc].metrics.invalid_count for loc in eligible):
            continue
        errors = [
            LocationErrors(
                loc, acc_test[h][loc].origins,
                cand_eval[h][loc].abs_errors, pers_eval[h][loc].abs_errors,
            )
            for loc in eligible
            if len(acc_test[h][loc].origins) > 0
        ]
        if not errors:
            continue
        boot[h] = paired_block_bootstrap(
            errors,
            block_days=prereg_cfg.bootstrap.block_days,
            resamples=prereg_cfg.bootstrap.resamples,
            seed=prereg_cfg.bootstrap.seed,
        )
        intervals.extend(interval_records(selected, h, boot[h]))

    rows = location_table(
        {loc: (pers_eval[3][loc].metrics, cand_eval[3][loc].metrics) for loc in locs}, eligible)
    wins = count_location_wins(rows, eligible)

    gate_metrics = SelectedCandidateMetrics(
        test_period_days=_period_days(spec.test),
        eligible_locations=tuple(eligible),
        events_above_100_at_3h=int(pooled["cand"][3].events_above_100),
        candidate_mae={h: pooled["cand"][h].mae for h in HORIZONS},
        persistence_mae={h: pooled["pers"][h].mae for h in HORIZONS},
        climatology_mae={h: pooled["clim"][h].mae for h in HORIZONS},
        relative_mae_reduction={
            h: pooled_relative_mae_reduction(pooled["cand"][h], pooled["pers"][h]) for h in HORIZONS
        },
        ci_lower_bound={h: (boot[h].pooled.ci_low if boot[h] is not None else None) for h in HORIZONS},
        recall_above_100_candidate=pooled["cand"][3].recall_above_100,
        recall_above_100_persistence=pooled["pers"][3].recall_above_100,
        location_wins=int(wins),
        invalid_forecasts=int(sum(
            cand_eval[h][loc].metrics.invalid_count for h in HORIZONS for loc in eligible
        )),
    )
    gate = evaluate_gate(gate_metrics, prereg_cfg)

    accounting = tuple(
        accounting_record(loc, "test", h, acc_test[h][loc]) for h in HORIZONS for loc in locs
    )
    report = TestReportData(
        provenance=_provenance(pre, paths, freeze_commit, {selected: recorded[selected]},
                               freeze_commit=freeze_commit),
        periods=period_bounds_from_spec(spec),
        accounting=accounting,
        eligible_locations=tuple(eligible),
        selected_candidate=selected,
        selected_records=_method_records(selected, cand_eval, eligible),
        baseline_records=_method_records("persistence", pers_eval, eligible)
        + _method_records("climatology", clim_eval, eligible),
        intervals=tuple(intervals),
        location_wins=location_win_records(selected, rows),
        gate=gate,
        location_win_count=int(wins),
    )
    report_paths = write_test_report(paths.out_dir, report)

    return {
        "stage": "test",
        "selected_candidate": selected,
        "outcome": gate.outcome.value,
        "eligible_locations": tuple(eligible),
        "gate": gate,
        "report_paths": tuple(str(p) for p in report_paths),
    }


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m phase_d.run",
        allow_abbrev=False,
        description="Phase D-A evaluation: one stage per invocation (develop or test).",
    )
    parser.add_argument("--stage", action="append", default=None,
                        help="develop or test (exactly one per invocation)")
    parser.add_argument("--dataset", default=None, help="approved dataset file (outside the repository)")
    parser.add_argument("--prereg", default=None, help=f"default {PREREGISTRATION_PATH}")
    parser.add_argument("--out-dir", dest="out_dir", default=None, help=f"default {DEFAULT_OUT_DIR}")
    parser.add_argument("--freeze", default=None, help=f"default {FREEZE_PATH}")
    parser.add_argument("--manifest", default=None, help=f"default {MANIFEST_PATH}")
    parser.add_argument("--candidates-dir", dest="candidates_dir", default=None,
                        help=f"default {DEFAULT_CANDIDATES_DIR}")
    parser.add_argument("--repo-root", dest="repo_root", default=None,
                        help="repository root (default: the package's parent directory)")
    return parser


def _parse(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    """Parse and validate the command line; reads no file."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    stages = args.stage or []
    if len(stages) == 0:
        parser.error("exactly one --stage is required (develop or test)")
    if len(stages) > 1:
        parser.error("only one --stage per invocation (got several); run each stage separately")
    if stages[0] not in STAGES:
        parser.error(f"unknown --stage {stages[0]!r}; use exactly one of: develop, test")
    if args.dataset is None:
        parser.error("--dataset is required")
    args.stage = stages[0]
    return args


def main(argv: Optional[Sequence[str]] = None, runner: Optional[GitRunner] = None) -> int:
    """Run one stage. Returns 0 on success and 2 for a refusal or an error."""
    try:
        args = _parse(argv)
    except SystemExit as exc:
        code = exc.code
        if isinstance(code, int):
            return code
        return 0 if code is None else EXIT_REFUSED
    runner_fn = run_develop if args.stage == "develop" else run_test
    try:
        result = runner_fn(
            args.dataset, args.prereg, args.out_dir, args.freeze, args.manifest,
            args.candidates_dir, args.repo_root, runner,
        )
    except _REFUSALS as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    if args.stage == "develop":
        print(f"develop complete: selected candidate {result['selected_candidate']}")
        print(f"freeze file written: {result['freeze_path']}")
    else:
        print(f"test complete: selected candidate {result['selected_candidate']}")
        print(f"gate outcome: {result['outcome']}")
    for path in result["report_paths"]:
        print(f"report written: {path}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
