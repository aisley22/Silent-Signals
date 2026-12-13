"""Selected_Candidate rule (Requirements 10.4, 10.11 to 10.15).

``select_candidate`` is a pure function of Validation_Period results and the
pre-registered rule. It takes no accessor and no Test_Period data, uses no
randomness, and its answer does not depend on the order of the input mapping.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping

from phase_d.config import SelectionRule

HORIZONS = (1, 3, 6)
KNOWN_TIE_BREAKERS = ("validation_mae_3h", "feature_count", "name_ascending")


@dataclass(frozen=True)
class CandidateValidation:
    """Pooled Validation_Period results for one candidate.

    ``mae_by_horizon`` holds the pooled MAE (Common_Origin_Set, clipped
    forecasts, all locations) for the 1, 3 and 6 hour Horizons.
    """

    name: str
    feature_count: int
    mae_by_horizon: Mapping[int, float]
    invalid_count: int


def _mean_mae(c: CandidateValidation) -> float:
    total = 0.0
    for h in HORIZONS:
        if h not in c.mae_by_horizon:
            raise ValueError(f"candidate {c.name!r} has no validation MAE for horizon {h}")
        v = c.mae_by_horizon[h]
        if not math.isfinite(v):
            raise ValueError(f"candidate {c.name!r} has a non-finite MAE for horizon {h}")
        total += float(v)
    return total / len(HORIZONS)


def select_candidate(validation: Mapping[str, CandidateValidation], rule: SelectionRule) -> str:
    """Return the name of the Selected_Candidate."""
    if not validation:
        raise ValueError("no candidates to select from")
    for tb in rule.tie_breakers:
        if tb not in KNOWN_TIE_BREAKERS:
            raise ValueError(f"unknown tie-breaker {tb!r}")
    tol = rule.tolerance
    means: dict[str, float] = {}
    for key, c in validation.items():
        if key != c.name:
            raise ValueError(f"mapping key {key!r} differs from candidate name {c.name!r}")
        means[key] = _mean_mae(c)

    valid = [n for n in validation if validation[n].invalid_count <= 0]
    group = valid if valid else list(validation)

    m_min = min(means[n] for n in group)
    tied = [n for n in group if means[n] - m_min <= tol]

    for tb in rule.tie_breakers:
        if len(tied) == 1:
            break
        if tb == "validation_mae_3h":
            best = min(validation[n].mae_by_horizon[3] for n in tied)
            tied = [n for n in tied if validation[n].mae_by_horizon[3] - best <= tol]
        elif tb == "feature_count":
            fewest = min(validation[n].feature_count for n in tied)
            tied = [n for n in tied if validation[n].feature_count == fewest]
        else:  # name_ascending
            tied = [min(tied)]

    # Names are unique, so a final plain string order always leaves one.
    return min(tied)
