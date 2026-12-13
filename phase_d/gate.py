"""Decision_Gate (Requirement 9): a pure function of the metrics and the
pre-registration.

The gate scores ONE candidate, the Selected_Candidate. It has no argument for
another candidate, no threshold argument, no default threshold, no clipping
parameter and no override. Every threshold is read from the loaded
Preregistration; a missing threshold raises PreregistrationError. No check
limits the number or share of clipped forecasts. Standard library only; no
clock, environment or network access.

Conventions: MAE reductions are fractions (0.05 means 5 percent); recall values
are fractions in [0, 1]; the recall threshold is in percentage points.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Optional

from phase_d.config import HORIZONS, Preregistration, required_location_wins
from phase_d.errors import PreregistrationError

# Documented tolerance for the recall comparison in percentage points. It only
# absorbs floating-point noise from the fraction-to-points conversion.
RECALL_PP_TOLERANCE = 1e-9


class Outcome(Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class GateCheck:
    name: str
    required: str
    observed: str
    passed: bool


@dataclass(frozen=True)
class GateResult:
    outcome: Outcome
    data_checks: tuple[GateCheck, ...]
    rule_checks: tuple[GateCheck, ...]


@dataclass(frozen=True)
class SelectedCandidateMetrics:
    """Pooled results of the Selected_Candidate over ELIGIBLE locations only.

    Per-horizon mappings are keyed by the Horizons 1, 3 and 6; a missing key or
    a None value means "not available". ``invalid_forecasts`` counts the
    candidate's Invalid_Forecasts over all Eligible_Locations, Horizons and
    Test_Period origins (not at non-eligible locations).
    """
    test_period_days: int
    eligible_locations: tuple[str, ...]
    events_above_100_at_3h: int
    candidate_mae: Mapping[int, Optional[float]]
    persistence_mae: Mapping[int, Optional[float]]
    climatology_mae: Mapping[int, Optional[float]]
    relative_mae_reduction: Mapping[int, Optional[float]]
    ci_lower_bound: Mapping[int, Optional[float]]
    recall_above_100_candidate: Optional[float]
    recall_above_100_persistence: Optional[float]
    location_wins: int
    invalid_forecasts: int


def _get(mapping: Mapping[int, Optional[float]], h: int) -> Optional[float]:
    v = mapping.get(h) if mapping is not None else None
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def _opt(v: Optional[float]) -> Optional[float]:
    return _get({0: v}, 0)


def _fmt(v: Optional[float], pct: bool = False) -> str:
    if v is None:
        return "not available"
    return f"{v * 100:.2f}%" if pct else f"{v:.4f}"


def _need(value, what: str):
    if value is None:
        raise PreregistrationError(f"preregistration threshold missing: {what}")
    return value


def _read_thresholds(prereg: Preregistration):
    if prereg is None:
        raise PreregistrationError("preregistration is required (no default thresholds)")
    th = _need(getattr(prereg, "thresholds", None), "thresholds")
    dr = _need(getattr(prereg, "data_requirements", None), "data_requirements")
    rel = _need(th.relative_mae_reduction_min, "relative_mae_reduction_min")
    for h in HORIZONS:
        _need(rel.get(h), f"relative_mae_reduction_min[{h}]")
    _need(th.ci_lower_bound_min, "ci_lower_bound_min")
    _need(th.not_worse_than_climatology, "not_worse_than_climatology")
    _need(th.recall_above_100_max_drop_pp, "recall_above_100_max_drop_pp")
    _need(th.location_win_fraction_min, "location_win_fraction_min")
    _need(th.invalid_forecasts_max, "invalid_forecasts_max")
    for name in ("test_days_min", "eligible_locations_min", "events_above_100_min_at_3h"):
        _need(getattr(dr, name, None), name)
    return th, dr


def evaluate_gate(metrics: SelectedCandidateMetrics, prereg: Preregistration) -> GateResult:
    """Return PASS, FAIL or INCONCLUSIVE for the Selected_Candidate."""
    th, dr = _read_thresholds(prereg)
    n_loc = len(metrics.eligible_locations)

    # 1. Data checks.
    data_checks = (
        GateCheck(
            "test_period_days",
            f">= {dr.test_days_min} days",
            f"{metrics.test_period_days} days",
            metrics.test_period_days >= dr.test_days_min,
        ),
        GateCheck(
            "eligible_locations",
            f">= {dr.eligible_locations_min} Eligible_Locations",
            f"{n_loc} Eligible_Locations",
            n_loc >= dr.eligible_locations_min,
        ),
        GateCheck(
            "events_above_100_at_3h",
            f">= {dr.events_above_100_min_at_3h} events above 100 at 3h (pooled)",
            f"{metrics.events_above_100_at_3h} events",
            metrics.events_above_100_at_3h >= dr.events_above_100_min_at_3h,
        ),
    )

    # 2. Rule checks (always evaluated; a None input fails the check).
    rel_ok, rel_req, rel_obs = True, [], []
    ci_ok, ci_req, ci_obs = True, [], []
    clim_ok, clim_obs = True, []
    for h in HORIZONS:
        need = th.relative_mae_reduction_min[h]
        red = _get(metrics.relative_mae_reduction, h)
        rel_req.append(f"{h}h >= {need * 100:.2f}%")
        rel_obs.append(f"{h}h {_fmt(red, True)}")
        rel_ok = rel_ok and red is not None and red >= need

        lo = _get(metrics.ci_lower_bound, h)
        ci_req.append(f"{h}h > {th.ci_lower_bound_min * 100:.2f}%")
        ci_obs.append(f"{h}h {_fmt(lo, True)}")
        ci_ok = ci_ok and lo is not None and lo > th.ci_lower_bound_min

        cand = _get(metrics.candidate_mae, h)
        clim = _get(metrics.climatology_mae, h)
        clim_obs.append(f"{h}h candidate {_fmt(cand)} vs climatology {_fmt(clim)}")
        clim_ok = clim_ok and cand is not None and clim is not None and cand <= clim
    if not th.not_worse_than_climatology:
        clim_ok = True  # pre-registered switch off (only ever read from the file)

    rc = _opt(metrics.recall_above_100_candidate)
    rp = _opt(metrics.recall_above_100_persistence)
    drop_pp = None if rc is None or rp is None else (rp - rc) * 100.0
    recall_ok = drop_pp is not None and drop_pp <= th.recall_above_100_max_drop_pp + RECALL_PP_TOLERANCE
    drop_txt = "not available" if drop_pp is None else f"{drop_pp:.2f} pp"

    need_wins = required_location_wins(n_loc, th.location_win_fraction_min)
    wins_ok = metrics.location_wins >= need_wins
    inv_ok = metrics.invalid_forecasts <= th.invalid_forecasts_max
    frac = th.location_win_fraction_min

    rule_checks = (
        GateCheck("relative_mae_reduction_vs_persistence", "; ".join(rel_req), "; ".join(rel_obs), rel_ok),
        GateCheck("ci_lower_bound", "; ".join(ci_req), "; ".join(ci_obs), ci_ok),
        GateCheck(
            "not_worse_than_climatology",
            "candidate MAE <= Climatology_Baseline MAE at every Horizon",
            "; ".join(clim_obs),
            clim_ok,
        ),
        GateCheck(
            "recall_above_100_at_3h",
            f"persistence recall - candidate recall <= {th.recall_above_100_max_drop_pp} pp",
            f"drop {drop_txt} (candidate {_fmt(rc, True)}, persistence {_fmt(rp, True)})",
            recall_ok,
        ),
        GateCheck(
            "location_wins",
            f">= {need_wins} of {n_loc} Eligible_Locations "
            f"(ceil({frac.numerator}/{frac.denominator} x N))",
            f"{metrics.location_wins} wins",
            wins_ok,
        ),
        GateCheck(
            "invalid_forecasts",
            f"<= {th.invalid_forecasts_max} Invalid_Forecasts at Eligible_Locations",
            f"{metrics.invalid_forecasts}",
            inv_ok,
        ),
    )

    # 3. Outcome.
    if not all(c.passed for c in data_checks):
        outcome = Outcome.INCONCLUSIVE
    elif not all(c.passed for c in rule_checks):
        outcome = Outcome.FAIL
    else:
        outcome = Outcome.PASS
    return GateResult(outcome, data_checks, rule_checks)
