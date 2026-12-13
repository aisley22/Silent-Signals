"""Regression check of the existing rules against the synthetic scenario files.

This is NOT model evidence (Requirement 13). The synthetic labels were produced by
the existing classifier, so they only confirm that the rules have not changed.
The files are read only.
"""

import csv
from pathlib import Path

import pytest

from app.classifier import classify_aqi

REPO_ROOT = Path(__file__).resolve().parent.parent
PHASE_D_DIR = Path(__file__).resolve().parent

SYNTHETIC_FILES = [
    REPO_ROOT / "data" / "raw" / "environment_scenarios_full.csv",
    REPO_ROOT / "data" / "processed" / "development_scenarios.csv",
    REPO_ROOT / "data" / "processed" / "evaluation_scenarios.csv",
]

NON_PRODUCTION = {"conftest.py", "phase_d_support.py"}


def _production_modules():
    return sorted(
        p
        for p in PHASE_D_DIR.rglob("*.py")
        if not p.name.startswith("test_")
        and p.name not in NON_PRODUCTION
        and "__pycache__" not in p.parts
    )


@pytest.mark.parametrize("path", SYNTHETIC_FILES, ids=lambda p: p.name)
def test_classify_aqi_reproduces_synthetic_labels(path):
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert rows, f"{path.name} has no rows"
    for row in rows:
        raw = (row["us_aqi"] or "").strip()
        aqi = float(raw) if raw else None
        assert classify_aqi(aqi) == row["expected_aqi_category"], (
            f"{path.name} {row.get('scenario_id')}: us_aqi={raw!r}"
        )


def test_production_modules_do_not_reference_synthetic_data():
    modules = _production_modules()
    assert modules, "no phase_d production modules found"
    forbidden = ("data/raw", "data/processed", "data\\raw", "data\\processed")
    offenders = []
    for module in modules:
        text = module.read_text(encoding="utf-8")
        if any(token in text for token in forbidden):
            offenders.append(module.name)
    assert not offenders, f"production modules reference synthetic data: {offenders}"
