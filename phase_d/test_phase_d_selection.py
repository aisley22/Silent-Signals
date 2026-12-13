"""Property 5: Deterministic selection and test sealing.

**Validates: Requirements 10.11, 10.12, 10.13, 10.14, 10.15, 9.19**

Seeded random validation tables (no Hypothesis, no network). The report half
of Property 5 (no test entry for a non-selected candidate) is task 9.2.
"""
from __future__ import annotations

import dataclasses
import inspect
import itertools
import math

import numpy as np
import pytest

from phase_d import gate, models
from phase_d.config import SelectionRule
from phase_d.selection import CandidateValidation, select_candidate

TOL = 0.05
RULE = SelectionRule(
    criterion="mean_validation_mae",
    tolerance=TOL,
    tie_breakers=("validation_mae_3h", "feature_count", "name_ascending"),
)


def cv(name, m1, m3, m6, features=5, invalid=0):
    return CandidateValidation(name, features, {1: m1, 3: m3, 6: m6}, invalid)


def table(cands):
    return {c.name: c for c in cands}


def reference(cands, rule=RULE):
    """Independent re-implementation of the selection rule."""
    tol = rule.tolerance
    mean = {c.name: sum(c.mae_by_horizon[h] for h in (1, 3, 6)) / 3 for c in cands}
    pool = [c for c in cands if c.invalid_count <= 0] or list(cands)
    lo = min(mean[c.name] for c in pool)
    tied = [c for c in pool if mean[c.name] - lo <= tol]
    best3 = min(c.mae_by_horizon[3] for c in tied)
    tied = [c for c in tied if c.mae_by_horizon[3] - best3 <= tol]
    fewest = min(c.feature_count for c in tied)
    tied = [c for c in tied if c.feature_count == fewest]
    return sorted(c.name for c in tied)[0]


def random_candidates(rng):
    n = int(rng.integers(2, 7))
    names = [f"c{int(x)}" for x in rng.choice(100, size=n, replace=False)]
    base = float(rng.uniform(5, 20))
    cands = []
    for name in names:
        # Coarse offsets create many ties within tolerance.
        off = [float(rng.integers(0, 3)) * TOL * 0.4 + float(rng.uniform(0, 0.02)) for _ in range(3)]
        cands.append(
            CandidateValidation(
                name,
                int(rng.integers(1, 5)),
                {1: base + off[0], 3: base + off[1], 6: base + off[2]},
                int(rng.choice([0, 0, 0, 1, 3])),
            )
        )
    return cands


def orderings(cands, rng):
    if len(cands) <= 5:
        return list(itertools.permutations(cands))
    out = []
    for _ in range(120):
        idx = rng.permutation(len(cands))
        out.append(tuple(cands[i] for i in idx))
    return out


@pytest.mark.parametrize("seed", range(40))
def test_selection_order_independent_unique_and_matches_reference(seed):
    rng = np.random.default_rng(seed)
    cands = random_candidates(rng)
    expected = reference(cands)
    names = {c.name for c in cands}
    winners = set()
    for perm in orderings(cands, rng):
        w = select_candidate({c.name: c for c in perm}, RULE)
        assert isinstance(w, str) and w in names
        winners.add(w)
    assert winners == {expected}


def test_clear_winner():
    t = table([cv("a", 10, 10, 10), cv("b", 12, 12, 12), cv("c", 15, 15, 15)])
    assert select_candidate(t, RULE) == "a"


def test_tie_resolved_by_3h_mae():
    t = table([cv("a", 10.0, 10.04, 10.0), cv("b", 10.02, 10.0, 10.02)])
    # means differ by < tol; 3h MAEs differ by 0.04 < tol -> goes on to features
    t2 = table([cv("a", 10.0, 10.2, 10.0), cv("b", 10.1, 10.0, 10.1)])
    assert select_candidate(t2, RULE) == "b"
    assert select_candidate(t, RULE) == "a"  # 3h within tol, name decides


def test_tie_resolved_by_feature_count_then_name():
    t = table([cv("a", 10, 10, 10, features=6), cv("b", 10, 10, 10, features=3)])
    assert select_candidate(t, RULE) == "b"
    t = table([cv("z", 10, 10, 10, features=3), cv("m", 10, 10, 10, features=3), cv("q", 10, 10, 10, features=3)])
    assert select_candidate(t, RULE) == "m"


def test_invalid_forecast_candidate_ranked_last():
    t = table([cv("a", 5, 5, 5, invalid=2), cv("b", 20, 20, 20)])
    assert select_candidate(t, RULE) == "b"


def test_all_invalid_applies_normal_rule():
    t = table([cv("a", 5, 5, 5, invalid=2), cv("b", 20, 20, 20, invalid=1)])
    assert select_candidate(t, RULE) == "a"


def test_errors():
    ok = cv("a", 1, 1, 1)
    with pytest.raises(ValueError):
        select_candidate({}, RULE)
    with pytest.raises(ValueError):
        select_candidate({"a": CandidateValidation("a", 1, {1: 1.0, 3: 1.0}, 0)}, RULE)
    for bad in (math.nan, math.inf):
        with pytest.raises(ValueError):
            select_candidate({"a": cv("a", 1, bad, 1)}, RULE)
    with pytest.raises(ValueError):
        select_candidate({"a": ok}, dataclasses.replace(RULE, tie_breakers=("coin_flip",)))
    with pytest.raises(ValueError):
        select_candidate({"other": ok}, RULE)


def _param_names(fn):
    return list(inspect.signature(fn).parameters)


@pytest.mark.parametrize(
    "fn",
    [select_candidate, models.fit_ridge, models.tune_alpha, models.fit_candidate, gate.evaluate_gate],
)
def test_sealing_no_test_parameter(fn):
    for p in _param_names(fn):
        assert "test" not in p.lower(), f"{fn.__name__} has parameter {p!r}"


def test_select_candidate_signature_only_validation_and_rule():
    assert _param_names(select_candidate) == ["validation", "rule"]


def test_evaluate_gate_takes_exactly_metrics_and_prereg():
    assert _param_names(gate.evaluate_gate) == ["metrics", "prereg"]


def test_selected_metrics_hold_one_candidate_only():
    for f in dataclasses.fields(gate.SelectedCandidateMetrics):
        assert "candidate_name" not in f.name and "candidates" not in f.name
        assert not f.name.startswith("by_candidate")
    # The only candidate-valued fields are per-horizon mappings, never keyed by name.
    assert "candidate_mae" in {f.name for f in dataclasses.fields(gate.SelectedCandidateMetrics)}
