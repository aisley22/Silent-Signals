"""Load and validate the Phase D pre-registration, candidate and freeze files.

Standard library only. No default threshold values exist and no argument can
override them: a missing or malformed threshold raises PreregistrationError.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from phase_d.errors import PreregistrationError

HORIZONS: tuple[int, ...] = (1, 3, 6)
MANIFEST_PATH = "data/manifest.json"
PREREGISTRATION_PATH = "phase_d/preregistration.json"
FREEZE_PATH = "phase_d/freeze.json"
EXCLUSION_REASON_ORDER: tuple[str, ...] = (
    "origin_aqi_missing",
    "ground_truth_missing",
    "feature_missing",
)
GROUND_TRUTH_METHODS = ("published_value", "computed")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_COMMIT_RE = re.compile(r"^[0-9a-f]{7,64}$")


# --------------------------------------------------------------------------
# Dataclasses
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class DatasetInfo:
    id: str
    sha256: str
    review_approved: bool


@dataclass(frozen=True)
class GroundTruth:
    method: str
    table_version: str | None
    averaging: Mapping[str, Any]
    min_valid_hours: Mapping[str, Any]


@dataclass(frozen=True)
class SplitDates:
    train: tuple[str, str] | None
    validation: tuple[str, str] | None
    test: tuple[str, str] | None
    embargo_hours: int


@dataclass(frozen=True)
class OriginRules:
    exclusion_reason_order: tuple[str, ...]
    missing_value_rule: str


@dataclass(frozen=True)
class Clipping:
    min: float
    max: float


@dataclass(frozen=True)
class BootstrapSettings:
    block_days: int
    resamples: int
    seed: int | None


@dataclass(frozen=True)
class SelectionRule:
    criterion: str
    tolerance: float
    tie_breakers: tuple[str, ...]


@dataclass(frozen=True)
class Fraction:
    numerator: int
    denominator: int


@dataclass(frozen=True)
class Thresholds:
    relative_mae_reduction_min: Mapping[int, float]
    ci_lower_bound_min: float
    not_worse_than_climatology: bool
    recall_above_100_max_drop_pp: float
    location_win_fraction_min: Fraction
    invalid_forecasts_max: int


@dataclass(frozen=True)
class DataRequirements:
    test_days_min: int
    eligible_location_days_min: int
    eligible_locations_min: int
    events_above_100_min_at_3h: int


@dataclass(frozen=True)
class Preregistration:
    schema_version: int
    approved_on: str | None
    dataset: DatasetInfo
    ground_truth: GroundTruth
    horizons: tuple[int, ...]
    splits: SplitDates
    origins: OriginRules
    clipping: Clipping
    bootstrap: BootstrapSettings
    selection: SelectionRule
    thresholds: Thresholds
    data_requirements: DataRequirements
    candidates: tuple[str, ...]


@dataclass(frozen=True)
class CandidateConfig:
    name: str
    model: str
    target_mode: str
    us_aqi_lags_hours: tuple[int, ...]
    pollutants_at_origin: tuple[str, ...]
    weather_at_origin: tuple[str, ...]
    hour_of_day: bool
    alpha_grid: tuple[float, ...]

    @property
    def feature_count(self) -> int:
        return (
            len(self.us_aqi_lags_hours)
            + len(self.pollutants_at_origin)
            + len(self.weather_at_origin)
            + (1 if self.hour_of_day else 0)
        )

    @property
    def feature_fields(self) -> tuple[str, ...]:
        """Input fields read from the table (AQI, pollutants, weather)."""
        fields: list[str] = []
        if self.us_aqi_lags_hours:
            fields.append("us_aqi")
        fields.extend(self.pollutants_at_origin)
        fields.extend(self.weather_at_origin)
        return tuple(fields)


@dataclass(frozen=True)
class Freeze:
    selected_candidate: str
    preregistration_sha256: str
    candidate_config_sha256: Mapping[str, str]
    manifest_sha256: str
    dataset_sha256: str
    tuned_alpha: Mapping[int, float]
    validation_results: Mapping[str, Mapping[str, Any]]
    develop_commit: str


# --------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------

def _fail(msg: str) -> PreregistrationError:
    return PreregistrationError(msg)


def _read_json(path: str | Path, what: str) -> Mapping[str, Any]:
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise _fail(f"{what} cannot be read: {p} ({exc.__class__.__name__})") from exc
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise _fail(f"{what} is not valid JSON: {p}") from exc
    if not isinstance(data, dict):
        raise _fail(f"{what} must be a JSON object: {p}")
    return data


def _obj(parent: Mapping[str, Any], key: str, where: str) -> Mapping[str, Any]:
    if key not in parent:
        raise _fail(f"{where}: missing key '{key}'")
    val = parent[key]
    if not isinstance(val, dict):
        raise _fail(f"{where}.{key} must be an object")
    return val


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v not in (
        float("inf"), float("-inf"))


def _int(parent: Mapping[str, Any], key: str, where: str, minimum: int | None = None) -> int:
    if key not in parent:
        raise _fail(f"{where}: missing key '{key}'")
    v = parent[key]
    if not _is_int(v):
        raise _fail(f"{where}.{key} must be an integer")
    if minimum is not None and v < minimum:
        raise _fail(f"{where}.{key} must be at least {minimum}")
    return v


def _num(parent: Mapping[str, Any], key: str, where: str) -> float:
    if key not in parent:
        raise _fail(f"{where}: missing key '{key}'")
    v = parent[key]
    if not _is_num(v):
        raise _fail(f"{where}.{key} must be a finite number")
    return float(v)


def _bool(parent: Mapping[str, Any], key: str, where: str) -> bool:
    if key not in parent:
        raise _fail(f"{where}: missing key '{key}'")
    v = parent[key]
    if not isinstance(v, bool):
        raise _fail(f"{where}.{key} must be true or false")
    return v


def _str(parent: Mapping[str, Any], key: str, where: str) -> str:
    if key not in parent:
        raise _fail(f"{where}: missing key '{key}'")
    v = parent[key]
    if not isinstance(v, str) or not v.strip():
        raise _fail(f"{where}.{key} must be a non-empty string")
    return v


def _str_list(parent: Mapping[str, Any], key: str, where: str, non_empty: bool = False) -> tuple[str, ...]:
    if key not in parent:
        raise _fail(f"{where}: missing key '{key}'")
    v = parent[key]
    if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
        raise _fail(f"{where}.{key} must be a list of non-empty strings")
    if non_empty and not v:
        raise _fail(f"{where}.{key} must not be empty")
    if len(set(v)) != len(v):
        raise _fail(f"{where}.{key} contains duplicates")
    return tuple(v)


def _sha(parent: Mapping[str, Any], key: str, where: str) -> str:
    v = _str(parent, key, where)
    if not _SHA256_RE.match(v):
        raise _fail(f"{where}.{key} must be a lowercase 64-character sha256 hex string")
    return v


# --------------------------------------------------------------------------
# Pre-registration
# --------------------------------------------------------------------------

def _parse_thresholds(raw: Mapping[str, Any]) -> Thresholds:
    w = "thresholds"
    rel_raw = _obj(raw, "relative_mae_reduction_min", w)
    if set(rel_raw.keys()) != {str(h) for h in HORIZONS}:
        raise _fail(f"{w}.relative_mae_reduction_min must have exactly the keys 1, 3, 6")
    rel: dict[int, float] = {}
    for h in HORIZONS:
        v = rel_raw[str(h)]
        if not _is_num(v) or v < 0:
            raise _fail(f"{w}.relative_mae_reduction_min['{h}'] must be a non-negative number")
        rel[h] = float(v)
    ci = _num(raw, "ci_lower_bound_min", w)
    ncl = _bool(raw, "not_worse_than_climatology", w)
    drop = _num(raw, "recall_above_100_max_drop_pp", w)
    if drop < 0:
        raise _fail(f"{w}.recall_above_100_max_drop_pp must be non-negative")
    frac_raw = _obj(raw, "location_win_fraction_min", w)
    num = _int(frac_raw, "numerator", f"{w}.location_win_fraction_min", 1)
    den = _int(frac_raw, "denominator", f"{w}.location_win_fraction_min", 1)
    if num > den:
        raise _fail(f"{w}.location_win_fraction_min must not exceed 1")
    inv = _int(raw, "invalid_forecasts_max", w, 0)
    return Thresholds(
        relative_mae_reduction_min=rel,
        ci_lower_bound_min=ci,
        not_worse_than_climatology=ncl,
        recall_above_100_max_drop_pp=drop,
        location_win_fraction_min=Fraction(num, den),
        invalid_forecasts_max=inv,
    )


def _parse_data_requirements(raw: Mapping[str, Any]) -> DataRequirements:
    w = "data_requirements"
    return DataRequirements(
        test_days_min=_int(raw, "test_days_min", w, 1),
        eligible_location_days_min=_int(raw, "eligible_location_days_min", w, 1),
        eligible_locations_min=_int(raw, "eligible_locations_min", w, 1),
        events_above_100_min_at_3h=_int(raw, "events_above_100_min_at_3h", w, 1),
    )


def _parse_split_pair(splits: Mapping[str, Any], key: str, complete: bool) -> tuple[str, str] | None:
    v = splits.get(key)
    empty = v is None or (isinstance(v, list) and (len(v) == 0 or all(x in ("", None, "start", "end") for x in v)))
    if empty and not complete:
        return None
    if (
        not isinstance(v, list)
        or len(v) != 2
        or not all(isinstance(x, str) and x.strip() for x in v)
        or not v[0] < v[1]
    ):
        raise _fail(f"splits.{key} must be [start, end] with non-empty ISO strings and start < end")
    return (v[0], v[1])


def load_preregistration(
    path: str | Path,
    *,
    allow_incomplete: bool = False,
    require_approval: bool = True,
) -> Preregistration:
    """Load and validate a pre-registration file.

    Modes:
    - default: every field is required, including dataset.review_approved true
      and approved_on.
    - require_approval=False: approved_on may be missing and review_approved may
      be false; every other field is still required.
    - allow_incomplete=True: skeleton check only. Dataset, ground-truth, split,
      seed and approval fields may be unset; thresholds and the other fixed
      parts are always validated.
    """
    raw = _read_json(path, "Pre-registration")
    w = "preregistration"
    complete = not allow_incomplete
    need_approval = complete and require_approval

    schema_version = _int(raw, "schema_version", w, 1)

    # approved_on
    approved_on = raw.get("approved_on")
    if need_approval:
        if not isinstance(approved_on, str) or not approved_on.strip():
            raise _fail("preregistration.approved_on is required")
    elif approved_on is not None and not (isinstance(approved_on, str)):
        raise _fail("preregistration.approved_on must be a string")
    if isinstance(approved_on, str) and not approved_on.strip():
        approved_on = None
    # An unfilled placeholder such as "<date of the Approval_Gate>" is not a date.
    if isinstance(approved_on, str) and approved_on.startswith("<"):
        if need_approval:
            raise _fail("preregistration.approved_on is a placeholder")
        approved_on = None

    # dataset
    ds = _obj(raw, "dataset", w)
    review_approved = ds.get("review_approved", False)
    if not isinstance(review_approved, bool):
        raise _fail("dataset.review_approved must be true or false")
    ds_id = ds.get("id", "")
    ds_sha = ds.get("sha256", "")
    if not isinstance(ds_id, str) or not isinstance(ds_sha, str):
        raise _fail("dataset.id and dataset.sha256 must be strings")
    if complete:
        if not ds_id.strip():
            raise _fail("dataset.id is required")
        if not _SHA256_RE.match(ds_sha):
            raise _fail("dataset.sha256 must be a lowercase 64-character sha256 hex string")
        if need_approval and review_approved is not True:
            raise _fail("dataset.review_approved must be true (no Approved_Dataset)")
    elif ds_sha and not _SHA256_RE.match(ds_sha):
        raise _fail("dataset.sha256 must be empty or a sha256 hex string")
    dataset = DatasetInfo(ds_id, ds_sha, review_approved)

    # target
    target = _obj(raw, "target", w)
    if target.get("variable") != "us_aqi":
        raise _fail("target.variable must be 'us_aqi'")
    if target.get("horizons_hours") != list(HORIZONS):
        raise _fail("target.horizons_hours must be [1, 3, 6]")

    # ground truth
    gt = _obj(raw, "ground_truth", w)
    method = gt.get("method")
    table_version = gt.get("table_version")
    if complete:
        if method not in GROUND_TRUTH_METHODS:
            raise _fail("ground_truth.method must be 'published_value' or 'computed'")
        if not isinstance(table_version, str) or not table_version.strip():
            raise _fail("ground_truth.table_version must be a non-empty string")
    else:
        if method not in (None, "") and method not in GROUND_TRUTH_METHODS:
            # allows the unset placeholder text of the skeleton
            if not (isinstance(method, str) and "|" in method):
                raise _fail("ground_truth.method is malformed")
            method = None
        if method == "":
            method = None
        if table_version is not None and not isinstance(table_version, str):
            raise _fail("ground_truth.table_version must be a string or null")
    averaging = gt.get("averaging", {})
    min_valid = gt.get("min_valid_hours", {})
    if not isinstance(averaging, dict) or not isinstance(min_valid, dict):
        raise _fail("ground_truth.averaging and min_valid_hours must be objects")
    ground_truth = GroundTruth(method, table_version, dict(averaging), dict(min_valid))

    # splits
    sp = _obj(raw, "splits", w)
    embargo = _int(sp, "embargo_hours", "splits", 1)
    if embargo < max(HORIZONS) or embargo < 24:
        raise _fail("splits.embargo_hours must be at least 24 and at least the largest Horizon")
    splits = SplitDates(
        train=_parse_split_pair(sp, "train", complete),
        validation=_parse_split_pair(sp, "validation", complete),
        test=_parse_split_pair(sp, "test", complete),
        embargo_hours=embargo,
    )

    # origins
    og = _obj(raw, "origins", w)
    order = _str_list(og, "exclusion_reason_order", "origins", True)
    if order != EXCLUSION_REASON_ORDER:
        raise _fail(f"origins.exclusion_reason_order must be {list(EXCLUSION_REASON_ORDER)}")
    mvr = _str(og, "missing_value_rule", "origins")
    if mvr != "exclude_origin":
        raise _fail("origins.missing_value_rule must be 'exclude_origin'")
    origins = OriginRules(order, mvr)

    # clipping
    cl = _obj(raw, "clipping", w)
    cmin, cmax = _num(cl, "min", "clipping"), _num(cl, "max", "clipping")
    if not cmin < cmax:
        raise _fail("clipping.min must be less than clipping.max")
    clipping = Clipping(cmin, cmax)

    # bootstrap
    bs = _obj(raw, "bootstrap", w)
    seed = bs.get("seed")
    if complete:
        if not _is_int(seed):
            raise _fail("bootstrap.seed is required and must be an integer")
    elif seed is not None and not _is_int(seed):
        raise _fail("bootstrap.seed must be an integer or null")
    bootstrap = BootstrapSettings(
        block_days=_int(bs, "block_days", "bootstrap", 1),
        resamples=_int(bs, "resamples", "bootstrap", 1),
        seed=seed,
    )

    # selection
    se = _obj(raw, "selection", w)
    tol = _num(se, "tolerance", "selection")
    if tol < 0:
        raise _fail("selection.tolerance must be non-negative")
    selection = SelectionRule(
        criterion=_str(se, "criterion", "selection"),
        tolerance=tol,
        tie_breakers=_str_list(se, "tie_breakers", "selection", True),
    )

    thresholds = _parse_thresholds(_obj(raw, "thresholds", w))
    data_req = _parse_data_requirements(_obj(raw, "data_requirements", w))
    candidates = _str_list(raw, "candidates", w, True)

    return Preregistration(
        schema_version=schema_version,
        approved_on=approved_on,
        dataset=dataset,
        ground_truth=ground_truth,
        horizons=HORIZONS,
        splits=splits,
        origins=origins,
        clipping=clipping,
        bootstrap=bootstrap,
        selection=selection,
        thresholds=thresholds,
        data_requirements=data_req,
        candidates=candidates,
    )


# --------------------------------------------------------------------------
# Candidate files
# --------------------------------------------------------------------------

def _int_list(parent: Mapping[str, Any], key: str, where: str) -> tuple[int, ...]:
    if key not in parent:
        raise _fail(f"{where}: missing key '{key}'")
    v = parent[key]
    if not isinstance(v, list) or not all(_is_int(x) and x >= 0 for x in v):
        raise _fail(f"{where}.{key} must be a list of non-negative integers")
    if len(set(v)) != len(v):
        raise _fail(f"{where}.{key} contains duplicates")
    return tuple(v)


def load_candidate(path: str | Path) -> CandidateConfig:
    """Load and validate one candidate configuration file."""
    raw = _read_json(path, "Candidate configuration")
    w = "candidate"
    feats = _obj(raw, "features", w)
    grid = raw.get("alpha_grid")
    if (
        not isinstance(grid, list)
        or not grid
        or not all(_is_num(a) and a > 0 for a in grid)
        or len(set(grid)) != len(grid)
    ):
        raise _fail("candidate.alpha_grid must be a non-empty list of distinct positive numbers")
    model = _str(raw, "model", w)
    if model != "ridge":
        raise _fail("candidate.model must be 'ridge'")
    target_mode = _str(raw, "target_mode", w)
    if target_mode != "delta_from_persistence":
        raise _fail("candidate.target_mode must be 'delta_from_persistence'")
    cfg = CandidateConfig(
        name=_str(raw, "name", w),
        model=model,
        target_mode=target_mode,
        us_aqi_lags_hours=_int_list(feats, "us_aqi_lags_hours", "candidate.features"),
        pollutants_at_origin=_str_list(feats, "pollutants_at_origin", "candidate.features"),
        weather_at_origin=_str_list(feats, "weather_at_origin", "candidate.features"),
        hour_of_day=_bool(feats, "hour_of_day", "candidate.features"),
        alpha_grid=tuple(float(a) for a in grid),
    )
    if cfg.feature_count == 0:
        raise _fail("candidate must use at least one feature")
    return cfg


# --------------------------------------------------------------------------
# Freeze file
# --------------------------------------------------------------------------

_FREEZE_KEYS = frozenset({
    "schema_version",
    "selected_candidate",
    "preregistration_sha256",
    "candidate_config_sha256",
    "manifest_sha256",
    "dataset_sha256",
    "tuned_alpha",
    "validation_results",
    "develop_commit",
})


def load_freeze(path: str | Path) -> Freeze:
    """Load and validate freeze.json.

    The schema has no key for a hash of freeze.json itself; any unknown key
    (in particular one holding such a hash) is rejected.
    """
    raw = _read_json(path, "Freeze file")
    w = "freeze"
    unknown = sorted(set(raw) - _FREEZE_KEYS)
    if unknown:
        raise _fail(
            f"freeze: unexpected key(s) {unknown}; the freeze file must not contain "
            "a hash of itself or any other unknown key"
        )
    selected = _str(raw, "selected_candidate", w)
    prereg_sha = _sha(raw, "preregistration_sha256", w)
    manifest_sha = _sha(raw, "manifest_sha256", w)
    dataset_sha = _sha(raw, "dataset_sha256", w)

    cc = _obj(raw, "candidate_config_sha256", w)
    if not cc:
        raise _fail("freeze.candidate_config_sha256 must not be empty")
    cand_hashes: dict[str, str] = {}
    for name, h in cc.items():
        if not isinstance(h, str) or not _SHA256_RE.match(h):
            raise _fail(f"freeze.candidate_config_sha256['{name}'] must be a sha256 hex string")
        cand_hashes[name] = h
    if selected not in cand_hashes:
        raise _fail("freeze.selected_candidate is not in candidate_config_sha256")

    ta = _obj(raw, "tuned_alpha", w)
    if set(ta.keys()) != {str(h) for h in HORIZONS}:
        raise _fail("freeze.tuned_alpha must have exactly the keys 1, 3, 6")
    alphas: dict[int, float] = {}
    for h in HORIZONS:
        v = ta[str(h)]
        if not _is_num(v) or v <= 0:
            raise _fail(f"freeze.tuned_alpha['{h}'] must be a positive number")
        alphas[h] = float(v)

    vr = _obj(raw, "validation_results", w)
    if set(vr.keys()) != set(cand_hashes.keys()):
        raise _fail("freeze.validation_results must cover exactly the registered candidates")
    results: dict[str, Mapping[str, Any]] = {}
    for name, res in vr.items():
        if not isinstance(res, dict) or not res:
            raise _fail(f"freeze.validation_results['{name}'] must be a non-empty object")
        results[name] = dict(res)

    commit = _str(raw, "develop_commit", w)
    if not _COMMIT_RE.match(commit):
        raise _fail("freeze.develop_commit must be a lowercase hex commit hash")

    return Freeze(
        selected_candidate=selected,
        preregistration_sha256=prereg_sha,
        candidate_config_sha256=cand_hashes,
        manifest_sha256=manifest_sha,
        dataset_sha256=dataset_sha,
        tuned_alpha=alphas,
        validation_results=results,
        develop_commit=commit,
    )


# --------------------------------------------------------------------------
# Location-win count
# --------------------------------------------------------------------------

def required_location_wins(n_locations: int, fraction: Fraction | None = None, *,
                           numerator: int | None = None,
                           denominator: int | None = None) -> int:
    """Return ceil(numerator * N / denominator) using integer arithmetic only.

    Pass the pre-registered Fraction (thresholds.location_win_fraction_min) or
    explicit numerator and denominator. There is no default fraction.
    """
    if fraction is not None:
        numerator, denominator = fraction.numerator, fraction.denominator
    if numerator is None or denominator is None:
        raise PreregistrationError("location-win fraction is required (no default)")
    if not (_is_int(n_locations) and _is_int(numerator) and _is_int(denominator)):
        raise PreregistrationError("location-win inputs must be integers")
    if n_locations < 0 or numerator < 0 or denominator < 1:
        raise PreregistrationError("location-win inputs out of range")
    return (numerator * n_locations + denominator - 1) // denominator
