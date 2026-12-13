"""Isolation of the explanation module from the forecasting evaluation.

Requirements 14.11, 14.13 and 14.14: ``phase_d.explanations`` is imported by no
production module, the forecasting stages complete with the module absent, and
the module uses only the standard library and the permitted ``app`` modules and
holds no provider name, URL or credential text. Requirements 14.12 and 1.5 permit
only ``app.classifier``, ``app.recommendations`` and ``app.validation`` from
``app/``; ``app.constants`` and ``app.models`` are NOT permitted. Plain pytest,
no network.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

from phase_d.run import main

PHASE_D_DIR = Path(__file__).resolve().parent
REPO_ROOT = PHASE_D_DIR.parent
TARGET = "phase_d.explanations"
PERMITTED_APP_MODULES = {"app.classifier", "app.recommendations", "app.validation"}

COMMIT = "0123456789abcdef0123456789abcdef01234567"
LOCATIONS = ("loc_a", "loc_b")
TEST_DAYS = 100
N_HOURS_BEFORE_TEST = (31 + 11) * 24
N_HOURS = N_HOURS_BEFORE_TEST + TEST_DAYS * 24
VALUE_RANGES = {
    "pm2_5": (1, 60), "pm10": (1, 90), "nitrogen_dioxide": (5, 40), "ozone": (20, 90),
    "sulphur_dioxide": (1, 15), "carbon_monoxide": (100, 600),
    "temperature_2m": (0, 30), "relative_humidity_2m": (30, 95),
    "wind_speed_10m": (0, 12), "precipitation": (0, 2),
}
VALUE_FIELDS = ("us_aqi", *VALUE_RANGES)

CANDIDATES = {
    "ridge_ar": {
        "name": "ridge_ar", "model": "ridge", "target_mode": "delta_from_persistence",
        "features": {"us_aqi_lags_hours": [0, 1, 2], "pollutants_at_origin": [],
                     "weather_at_origin": [], "hour_of_day": True},
        "alpha_grid": [0.1, 1.0, 10.0],
    },
    "ridge_full": {
        "name": "ridge_full", "model": "ridge", "target_mode": "delta_from_persistence",
        "features": {"us_aqi_lags_hours": [0, 1, 2, 3], "pollutants_at_origin": ["pm2_5"],
                     "weather_at_origin": ["temperature_2m"], "hour_of_day": True},
        "alpha_grid": [0.1, 1.0, 10.0],
    },
}


# --------------------------------------------------------------------------
# Static checks
# --------------------------------------------------------------------------

def _imported_modules(path: Path) -> set:
    """Absolute dotted names imported by the file, resolving relative imports."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:  # relative: anchored in package phase_d
                base = "phase_d" + ("." + base if base else "")
            found.add(base)
            for alias in node.names:
                found.add(f"{base}.{alias.name}" if base else alias.name)
    return found


def _is_test_file(path: Path) -> bool:
    return path.name.startswith("test_") or path.name == "conftest.py"


def test_only_test_files_import_explanations():
    files = sorted(PHASE_D_DIR.glob("*.py"))
    assert (PHASE_D_DIR / "explanations.py") in files
    offenders = [p.name for p in files
                 if not _is_test_file(p) and TARGET in _imported_modules(p)]
    assert offenders == []


def test_explanations_imports_no_other_phase_d_module():
    imports = _imported_modules(PHASE_D_DIR / "explanations.py")
    assert not [m for m in imports if m == "phase_d" or m.startswith("phase_d.")]


def test_explanations_uses_only_stdlib_and_permitted_app_modules():
    path = PHASE_D_DIR / "explanations.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    stdlib = set(sys.stdlib_module_names)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative import in explanations.py"
            roots = {node.module}
        else:
            continue
        for name in roots:
            top = name.split(".")[0]
            if top == "app":
                assert name in PERMITTED_APP_MODULES, name
            else:
                assert top in stdlib, name


def test_permitted_app_modules_are_exactly_the_approved_three():
    assert PERMITTED_APP_MODULES == {"app.classifier", "app.recommendations", "app.validation"}
    assert "app.constants" not in PERMITTED_APP_MODULES
    assert "app.models" not in PERMITTED_APP_MODULES


def test_app_modules_imported_by_explanations_are_subset_of_approved_three():
    imports = _imported_modules(PHASE_D_DIR / "explanations.py")
    app_imports = {m for m in imports if m == "app" or m.startswith("app.")}
    # "from app.x import y" also records "app.x.y"; reduce to the module name.
    imported_app_modules = {".".join(m.split(".")[:2]) for m in app_imports}
    assert imported_app_modules <= PERMITTED_APP_MODULES, imported_app_modules


def test_explanations_has_no_provider_url_or_credential_text():
    text = (PHASE_D_DIR / "explanations.py").read_text(encoding="utf-8").lower()
    banned = ["http://", "https://", "www.", "openai", "anthropic", "gemini", "bedrock",
              "cohere", "mistral", "huggingface", "azure", "api_key", "apikey", "api-key",
              "secret", "password", "bearer", "authorization", "token"]  # the docstring says "no credential"
    assert [b for b in banned if b in text] == []


def test_importing_run_does_not_import_explanations_in_fresh_interpreter():
    code = ("import sys, phase_d.run; "
            "assert 'phase_d.explanations' not in sys.modules, 'explanations imported'")
    result = subprocess.run([sys.executable, "-B", "-c", code], cwd=REPO_ROOT,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr


# --------------------------------------------------------------------------
# End to end with the module blocked
# --------------------------------------------------------------------------

def _dataset_text(seed: int = 7) -> str:
    rng = np.random.default_rng(seed)
    grid = np.datetime64("2024-01-01T00", "h") + np.arange(N_HOURS).astype("timedelta64[h]")
    lines = [",".join(["location_id", "time", *VALUE_FIELDS])]
    for loc in LOCATIONS:
        cols = {"us_aqi": rng.uniform(20.0, 80.0, N_HOURS)}
        for name, (lo, hi) in VALUE_RANGES.items():
            cols[name] = rng.uniform(lo, hi, N_HOURS)
        for i in range(N_HOURS):
            row = [loc, f"{grid[i]}:00:00Z"] + [repr(float(cols[f][i])) for f in VALUE_FIELDS]
            lines.append(",".join(row))
    return "\n".join(lines) + "\n"


def _prereg(dataset_sha: str) -> dict:
    return {
        "schema_version": 1, "approved_on": "2025-01-15",
        "dataset": {"id": "synthetic-iso-1", "sha256": dataset_sha, "review_approved": True},
        "target": {"variable": "us_aqi", "horizons_hours": [1, 3, 6]},
        "ground_truth": {"method": "published_value", "table_version": "synthetic",
                         "averaging": {}, "min_valid_hours": {}},
        "splits": {
            "train": ["2024-01-01T00:00:00Z", "2024-01-30T23:00:00Z"],
            "validation": ["2024-02-01T00:00:00Z", "2024-02-10T23:00:00Z"],
            "test": ["2024-02-12T00:00:00Z", "2024-05-21T23:00:00Z"],
            "embargo_hours": 24,
        },
        "origins": {"exclusion_reason_order": ["origin_aqi_missing", "ground_truth_missing",
                                                "feature_missing"],
                    "missing_value_rule": "exclude_origin"},
        "clipping": {"min": 0, "max": 500},
        "bootstrap": {"block_days": 7, "resamples": 200, "seed": 12345},
        "selection": {"criterion": "mean_over_horizons_of_pooled_validation_mae",
                      "tolerance": 1e-9,
                      "tie_breakers": ["validation_mae_3h", "feature_count", "name_ascending"]},
        "thresholds": {
            "relative_mae_reduction_min": {"1": 0.05, "3": 0.10, "6": 0.15},
            "ci_lower_bound_min": 0, "not_worse_than_climatology": True,
            "recall_above_100_max_drop_pp": 2,
            "location_win_fraction_min": {"numerator": 2, "denominator": 3},
            "invalid_forecasts_max": 0,
        },
        "data_requirements": {"test_days_min": 90, "eligible_location_days_min": 90,
                              "eligible_locations_min": 5, "events_above_100_min_at_3h": 50},
        "candidates": ["ridge_ar", "ridge_full"],
    }


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8", newline="\n")


def _fake_runner(repo: Path):
    def runner(args, cwd):
        if args[0] == "ls-files":
            return 0, "tracked\n"
        if args[:3] == ["diff", "--quiet", "HEAD"]:
            return 0, ""
        if args == ["rev-parse", "HEAD"]:
            return 0, COMMIT + "\n"
        if args == ["rev-parse", "--show-toplevel"]:
            return 0, str(repo) + "\n"
        raise AssertionError(f"unexpected git call: {args}")
    return runner


def test_forecasting_stages_complete_with_explanations_blocked(tmp_path, monkeypatch):
    # A None entry makes ``import phase_d.explanations`` raise ImportError.
    monkeypatch.setitem(sys.modules, TARGET, None)

    repo = tmp_path / "repo"
    outside = tmp_path / "outside"
    outside.mkdir()
    dataset = outside / "dataset.csv"
    dataset.write_text(_dataset_text(), encoding="utf-8", newline="\n")
    sha = hashlib.sha256(dataset.read_bytes()).hexdigest()
    _write_json(repo / "phase_d" / "preregistration.json", _prereg(sha))
    for name, cfg in CANDIDATES.items():
        _write_json(repo / "phase_d" / "candidates" / f"{name}.json", cfg)
    _write_json(repo / "data" / "manifest.json", {
        "dataset_id": "synthetic-iso-1", "source": "synthetic (test only)",
        "retrieval_date": "2025-01-01",
        "row_counts": {loc: TEST_DAYS for loc in LOCATIONS}, "sha256": sha,
    })
    out = tmp_path / "out"
    runner = _fake_runner(repo)

    def argv(stage):
        return ["--stage", stage, "--dataset", str(dataset), "--repo-root", str(repo),
                "--out-dir", str(out)]

    assert main(argv("develop"), runner=runner) == 0
    assert main(argv("test"), runner=runner) == 0

    assert (out / "test.json").is_file()
    assert sys.modules.get(TARGET, "absent") is None  # never replaced by a real import
    assert re.fullmatch(r"[0-9a-f]{64}", sha)
