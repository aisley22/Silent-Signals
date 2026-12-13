"""End-to-end test of phase_d.run: ``develop`` and then ``test`` as two separate
invocations of ``main`` on a small seeded synthetic dataset.

Everything is built in pytest ``tmp_path``: a fake repository root (pre-registration,
two candidate configurations, manifest), the dataset in a separate directory outside
that root, and a FAKE Git runner. The data exercises code paths only; it is never
evidence of model quality.

Hand-computed layout (all times UTC, hourly grid starting 2024-01-01T00):

* Train      2024-01-01T00 .. 2024-01-30T23   (30 days)
* Validation 2024-02-01T00 .. 2024-02-10T23   (10 days)
* Test       2024-02-12T00 .. 2024-05-21T23   (100 days = 2400 hours)
* Embargo 24 hours (gaps are 25 hours).

Six locations. loc_a..loc_d have data for the whole Test_Period (100 days), loc_e
for its first 90 days and loc_f for its first 89 days. With the 3-hour Horizon and
the union of lags {0,1,2,3} of both candidates, the origins of a location whose
test data ends after ``D`` whole days (D*24 hours) are the hours 3 .. D*24-4 of
the Test_Period (the first 3 hours lack a lag value, the last 3 hours of data lack
a ground truth at t+3). They fall on days 0 .. D-1 (hour D*24-4 is hour 20 of day
D-1), so the distinct valid days are exactly ``D``: 100, 100, 100, 100, 90 and 89.
With the threshold of 90 days the Eligible_Location list is therefore exactly
loc_a .. loc_e, and loc_f is the deliberately ineligible one.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from phase_d.run import main

COMMIT = "0123456789abcdef0123456789abcdef01234567"
SEED = 12345
LOCATIONS = ("loc_a", "loc_b", "loc_c", "loc_d", "loc_e", "loc_f")
# Whole days of test data per location (see the module docstring).
TEST_DAYS = {"loc_a": 100, "loc_b": 100, "loc_c": 100, "loc_d": 100, "loc_e": 90, "loc_f": 89}
EXPECTED_ELIGIBLE = ("loc_a", "loc_b", "loc_c", "loc_d", "loc_e")

N_HOURS_BEFORE_TEST = (31 + 11) * 24  # 2024-01-01 .. 2024-02-11 inclusive
N_TEST_HOURS = 100 * 24
N_HOURS = N_HOURS_BEFORE_TEST + N_TEST_HOURS

VALUE_FIELDS = (
    "us_aqi", "pm2_5", "pm10", "nitrogen_dioxide", "ozone", "sulphur_dioxide",
    "carbon_monoxide", "temperature_2m", "relative_humidity_2m", "wind_speed_10m",
    "precipitation",
)

CANDIDATES = {
    "ridge_ar": {
        "name": "ridge_ar",
        "model": "ridge",
        "target_mode": "delta_from_persistence",
        "features": {
            "us_aqi_lags_hours": [0, 1, 2],
            "pollutants_at_origin": [],
            "weather_at_origin": [],
            "hour_of_day": True,
        },
        "alpha_grid": [0.1, 1.0, 10.0],
    },
    "ridge_full": {
        "name": "ridge_full",
        "model": "ridge",
        "target_mode": "delta_from_persistence",
        "features": {
            "us_aqi_lags_hours": [0, 1, 2, 3],
            "pollutants_at_origin": ["pm2_5"],
            "weather_at_origin": ["temperature_2m"],
            "hour_of_day": True,
        },
        "alpha_grid": [0.1, 1.0, 10.0],
    },
}


# --------------------------------------------------------------------------
# Local builders
# --------------------------------------------------------------------------

def _aqi_series(kind: str, n: int, k: int, rng: np.random.Generator) -> np.ndarray:
    if kind == "low_uniform":
        # i.i.d. uniform on [20, 80): no value can exceed 100 by construction.
        return rng.uniform(20.0, 80.0, n)
    if kind == "random_walk":
        # Gaussian random walk (step sd 1) from 200 + 10k. A random walk is a
        # martingale: the persistence forecast is already the best predictor, so
        # no model can reduce its MAE by the pre-registered 5/10/15 percent.
        walk = 200.0 + 10.0 * k + np.cumsum(rng.normal(0.0, 1.0, n))
        assert 0.0 < walk.min() and walk.max() < 500.0
        return walk
    raise ValueError(kind)


def build_dataset_text(kind: str, seed: int = 7) -> str:
    rng = np.random.default_rng(seed)
    grid = np.datetime64("2024-01-01T00", "h") + np.arange(N_HOURS).astype("timedelta64[h]")
    lines = [",".join(["location_id", "time", *VALUE_FIELDS])]
    for k, loc in enumerate(LOCATIONS):
        n_keep = N_HOURS_BEFORE_TEST + TEST_DAYS[loc] * 24
        cols = {"us_aqi": _aqi_series(kind, N_HOURS, k, rng)}
        for name, (lo, hi) in {
            "pm2_5": (1, 60), "pm10": (1, 90), "nitrogen_dioxide": (5, 40), "ozone": (20, 90),
            "sulphur_dioxide": (1, 15), "carbon_monoxide": (100, 600),
            "temperature_2m": (0, 30), "relative_humidity_2m": (30, 95),
            "wind_speed_10m": (0, 12), "precipitation": (0, 2),
        }.items():
            cols[name] = rng.uniform(lo, hi, N_HOURS)
        for i in range(n_keep):
            row = [loc, f"{grid[i]}:00:00Z"] + [repr(float(cols[f][i])) for f in VALUE_FIELDS]
            lines.append(",".join(row))
    return "\n".join(lines) + "\n"


def build_prereg(dataset_sha: str) -> dict:
    return {
        "schema_version": 1,
        "approved_on": "2025-01-15",
        "dataset": {"id": "synthetic-e2e-1", "sha256": dataset_sha, "review_approved": True},
        "target": {"variable": "us_aqi", "horizons_hours": [1, 3, 6]},
        "ground_truth": {
            "method": "published_value", "table_version": "synthetic",
            "averaging": {}, "min_valid_hours": {},
        },
        "splits": {
            "train": ["2024-01-01T00:00:00Z", "2024-01-30T23:00:00Z"],
            "validation": ["2024-02-01T00:00:00Z", "2024-02-10T23:00:00Z"],
            "test": ["2024-02-12T00:00:00Z", "2024-05-21T23:00:00Z"],
            "embargo_hours": 24,
        },
        "origins": {
            "exclusion_reason_order": [
                "origin_aqi_missing", "ground_truth_missing", "feature_missing",
            ],
            "missing_value_rule": "exclude_origin",
        },
        "clipping": {"min": 0, "max": 500},
        "bootstrap": {"block_days": 7, "resamples": 200, "seed": SEED},
        "selection": {
            "criterion": "mean_over_horizons_of_pooled_validation_mae",
            "tolerance": 1e-9,
            "tie_breakers": ["validation_mae_3h", "feature_count", "name_ascending"],
        },
        "thresholds": {
            "relative_mae_reduction_min": {"1": 0.05, "3": 0.10, "6": 0.15},
            "ci_lower_bound_min": 0,
            "not_worse_than_climatology": True,
            "recall_above_100_max_drop_pp": 2,
            "location_win_fraction_min": {"numerator": 2, "denominator": 3},
            "invalid_forecasts_max": 0,
        },
        "data_requirements": {
            "test_days_min": 90,
            "eligible_location_days_min": 90,
            "eligible_locations_min": 5,
            "events_above_100_min_at_3h": 50,
        },
        "candidates": ["ridge_ar", "ridge_full"],
    }


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8", newline="\n")


def build_world(tmp_path: Path, kind: str) -> dict:
    """Fake repository root, outside dataset and output directory."""
    repo = tmp_path / "repo"
    outside = tmp_path / "outside"
    outside.mkdir()
    dataset = outside / "dataset.csv"
    dataset.write_text(build_dataset_text(kind), encoding="utf-8", newline="\n")
    sha = hashlib.sha256(dataset.read_bytes()).hexdigest()
    _write_json(repo / "phase_d" / "preregistration.json", build_prereg(sha))
    for name, cfg in CANDIDATES.items():
        _write_json(repo / "phase_d" / "candidates" / f"{name}.json", cfg)
    _write_json(repo / "data" / "manifest.json", {
        "dataset_id": "synthetic-e2e-1", "source": "synthetic (test only)",
        "retrieval_date": "2025-01-01", "row_counts": {loc: TEST_DAYS[loc] for loc in LOCATIONS},
        "sha256": sha,
    })
    return {"repo": repo, "dataset": dataset, "out": tmp_path / "out", "sha": sha}


def make_runner(repo: Path):
    """Fake Git: everything is tracked and clean; HEAD is COMMIT; the work tree is ``repo``."""
    calls = []

    def runner(args, cwd):
        calls.append(list(args))
        if args[0] == "ls-files":
            return 0, "tracked\n"
        if args[:3] == ["diff", "--quiet", "HEAD"]:
            return 0, ""
        if args == ["rev-parse", "HEAD"]:
            return 0, COMMIT + "\n"
        if args == ["rev-parse", "--show-toplevel"]:
            return 0, str(repo) + "\n"
        raise AssertionError(f"unexpected git call: {args}")

    runner.calls = calls
    return runner


def argv(world: dict, stage: str) -> list:
    return ["--stage", stage, "--dataset", str(world["dataset"]),
            "--repo-root", str(world["repo"]), "--out-dir", str(world["out"])]


def run_both_stages(world: dict, capsys):
    runner = make_runner(world["repo"])
    assert main(argv(world, "develop"), runner=runner) == 0
    develop_files = sorted(p.name for p in world["out"].iterdir())
    freeze_path = world["repo"] / "phase_d" / "freeze.json"
    assert freeze_path.is_file()
    capsys.readouterr()
    # SEPARATE invocation for the test stage.
    assert main(argv(world, "test"), runner=runner) == 0
    stdout = capsys.readouterr().out
    report = json.loads((world["out"] / "test.json").read_text(encoding="utf-8"))
    return develop_files, freeze_path, report, stdout, runner


# --------------------------------------------------------------------------
# Shared checks
# --------------------------------------------------------------------------

def _forget_isolated_modules(monkeypatch) -> None:
    for name in ("phase_d.explanations", "phase_d.download"):
        monkeypatch.delitem(sys.modules, name, raising=False)


def check_isolated_modules_absent() -> None:
    assert "phase_d.explanations" not in sys.modules
    assert "phase_d.download" not in sys.modules


def check_report_fields(report: dict, world: dict) -> None:
    """Every field listed in Requirement 11.4 (and the test report items of 11.3/8.x)."""
    prov = report["provenance"]
    assert prov["commit_hash"] == COMMIT
    assert isinstance(prov["python_version"], str) and prov["python_version"]
    assert prov["numpy_version"] == np.__version__
    assert "pandas_version" in prov  # key present; value is null when pandas is absent
    assert prov["dataset_identifier"] == "synthetic-e2e-1"
    assert prov["dataset_sha256"] == world["sha"]
    prereg_file = world["repo"] / "phase_d" / "preregistration.json"
    assert prov["preregistration_sha256"] == hashlib.sha256(prereg_file.read_bytes()).hexdigest()
    assert set(prov["candidate_config_sha256"]) == {report["selected_candidate"]}
    cfg_file = world["repo"] / "phase_d" / "candidates" / f"{report['selected_candidate']}.json"
    assert prov["candidate_config_sha256"][report["selected_candidate"]] == \
        hashlib.sha256(cfg_file.read_bytes()).hexdigest()
    assert prov["freeze_commit_hash"] == COMMIT

    periods = report["periods"]
    assert periods == {
        "train_start": "2024-01-01T00:00:00", "train_end": "2024-01-30T23:00:00",
        "validation_start": "2024-02-01T00:00:00", "validation_end": "2024-02-10T23:00:00",
        "test_start": "2024-02-12T00:00:00", "test_end": "2024-05-21T23:00:00",
        "embargo_hours": 24,
    }

    # Configuration and seed: carried by every bootstrap interval record.
    assert report["intervals"], "bootstrap intervals are missing"
    for rec in report["intervals"]:
        assert (rec["seed"], rec["resamples"], rec["block_days"]) == (SEED, 200, 7)
        assert rec["numpy_version"] == np.__version__
        assert rec["method"] == report["selected_candidate"]
        assert all(rec[k] is not None for k in ("point", "ci_low", "ci_high"))
    assert {r["horizon"] for r in report["intervals"]} == {1, 3, 6}

    # Origin accounting: one row per location and Horizon, period "test".
    acc = report["origin_accounting"]
    assert len(acc) == len(LOCATIONS) * 3
    assert {a["period"] for a in acc} == {"test"}
    for a in acc:
        assert a["possible"] == a["final"] + sum(a["excluded_by_reason"].values())

    # Forecast statistics and metrics.
    selected = report["selected_candidate"]
    records = report["records"]
    stat_keys = {"forecast_count", "invalid_count", "clipped_count", "clipped_percentage",
                 "raw_below_min", "raw_above_max", "raw_min", "raw_max"}
    metric_keys = {"mae", "rmse", "category_accuracy", "recall_above_100", "events_above_100",
                   "n_origins"}
    for r in records:
        assert stat_keys | metric_keys <= set(r)
    pooled = {(r["method"], r["horizon"]) for r in records if r["location"] is None}
    assert pooled == {(m, h) for m in (selected, "persistence", "climatology") for h in (1, 3, 6)}
    for r in records:
        if r["location"] is None:
            assert r["invalid_count"] == 0 and r["mae"] is not None

    # Eligible_Location list and the Location_Win table.
    assert report["eligible_locations"] == list(EXPECTED_ELIGIBLE)
    wins = report["location_wins"]
    assert [w["location"] for w in wins] == list(LOCATIONS)
    assert {w["location"]: w["eligible"] for w in wins} == {
        loc: loc in EXPECTED_ELIGIBLE for loc in LOCATIONS}
    assert all(w["candidate"] == selected for w in wins)
    assert isinstance(report["location_win_count"], int)

    # Gate result with each check.
    gate = report["gate"]
    assert [c["name"] for c in gate["data_checks"]] == [
        "test_period_days", "eligible_locations", "events_above_100_at_3h"]
    assert [c["name"] for c in gate["rule_checks"]] == [
        "relative_mae_reduction_vs_persistence", "ci_lower_bound", "not_worse_than_climatology",
        "recall_above_100_at_3h", "location_wins", "invalid_forecasts"]
    for c in (*gate["data_checks"], *gate["rule_checks"]):
        assert set(c) == {"name", "required", "observed", "passed"}


def check_origin_accounting_by_hand(report: dict) -> None:
    """3-hour accounting computed by hand (union of lags is {0,1,2,3}).

    Full location (100 days = 2400 hours): possible = 2400 - 3 = 2397. Hours 0..2 lack
    a us_aqi lag value, so 3 origins are excluded: final = 2394.
    loc_e (90 days of data = 2160 hours): origins are hours 3..2156, so final = 2154.
    Exclusions: 3 (lag), hours 2157..2159 (3, no ground truth at t+3) and hours
    2160..2396 (237, no us_aqi at t, which is checked first).
    loc_f (89 days = 2136 hours): origins are hours 3..2132, so final = 2130.
    """
    by_loc = {a["location"]: a for a in report["origin_accounting"] if a["horizon"] == 3}
    assert (by_loc["loc_a"]["possible"], by_loc["loc_a"]["final"]) == (2397, 2394)
    assert by_loc["loc_a"]["excluded_by_reason"] == {"feature_missing:us_aqi": 3}
    assert by_loc["loc_e"]["final"] == 2154
    assert by_loc["loc_e"]["excluded_by_reason"] == {
        "feature_missing:us_aqi": 3, "ground_truth_missing": 3, "origin_aqi_missing": 237}
    assert by_loc["loc_f"]["final"] == 2130


def check_sealed_outputs(world: dict, develop_files, freeze_path, report) -> None:
    # develop wrote its report and the freeze file, and no test report.
    assert develop_files == ["develop.json", "develop.md"]
    freeze = json.loads(freeze_path.read_text(encoding="utf-8"))
    assert freeze["selected_candidate"] == report["selected_candidate"]
    assert freeze["selected_candidate"] in CANDIDATES
    assert set(freeze["candidate_config_sha256"]) == set(CANDIDATES)
    assert freeze["develop_commit"] == COMMIT
    develop = json.loads((world["out"] / "develop.json").read_text(encoding="utf-8"))
    assert set(develop["candidates"]) == set(CANDIDATES)  # develop lists every candidate
    assert develop["evaluated_period"] == "validation"
    # test wrote test.json and test.md.
    assert sorted(p.name for p in world["out"].iterdir()) == [
        "develop.json", "develop.md", "test.json", "test.md"]

    # The test report holds only the Selected_Candidate and the baselines.
    selected = report["selected_candidate"]
    other = next(n for n in CANDIDATES if n != selected)
    assert {r["method"] for r in report["records"]} == {selected, "persistence", "climatology"}
    for fname in ("test.json", "test.md"):
        assert other not in (world["out"] / fname).read_text(encoding="utf-8")
    assert report["evaluated_period"] == "test"


def gate_by_name(report: dict) -> dict:
    gate = report["gate"]
    return {c["name"]: c["passed"] for c in (*gate["data_checks"], *gate["rule_checks"])}


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------

def test_end_to_end_inconclusive_when_events_check_fails(tmp_path, monkeypatch, capsys):
    """Data variant where one data check fails by construction.

    Every us_aqi value is uniform on [20, 80), so NO observation exceeds 100: the
    pooled number of events above 100 at 3 hours is exactly 0, below the
    pre-registered minimum of 50. The other data checks hold by the layout: 100
    test days >= 90 and 5 Eligible_Locations >= 5. A failed data check gives
    INCONCLUSIVE whatever the rule checks say.
    """
    _forget_isolated_modules(monkeypatch)
    world = build_world(tmp_path, "low_uniform")
    develop_files, freeze_path, report, stdout, _ = run_both_stages(world, capsys)

    check_isolated_modules_absent()
    check_sealed_outputs(world, develop_files, freeze_path, report)
    check_report_fields(report, world)
    check_origin_accounting_by_hand(report)

    assert report["gate"]["outcome"] == "INCONCLUSIVE"
    assert "gate outcome: INCONCLUSIVE" in stdout
    data = {c["name"]: c for c in report["gate"]["data_checks"]}
    assert data["test_period_days"]["passed"] is True
    assert data["eligible_locations"]["passed"] is True
    assert data["events_above_100_at_3h"]["passed"] is False
    assert data["events_above_100_at_3h"]["observed"] == "0 events"
    pooled_3h = next(r for r in report["records"]
                     if r["method"] == report["selected_candidate"]
                     and r["horizon"] == 3 and r["location"] is None)
    assert pooled_3h["events_above_100"] == 0


def test_end_to_end_fail_when_candidate_cannot_beat_persistence(tmp_path, monkeypatch, capsys):
    """Data variant where every data check holds and the outcome is FAIL by construction.

    Each location is a Gaussian random walk (step sd 1) starting at 200 + 10k. The
    walk is far above 100, so the pooled events above 100 at 3 hours number about
    the whole 3-hour origin set (>> 50); the layout gives 100 test days and 5
    Eligible_Locations. All data checks hold. A random walk is a martingale: the
    persistence forecast is the conditional mean of the future value, and the other
    inputs are independent noise, so a ridge model cannot reduce the persistence MAE
    by 5 percent at 1 hour (needed: 5, 10 and 15 percent at 1, 3 and 6 hours). The
    relative-reduction rule check fails and the outcome is FAIL, not PASS.
    """
    _forget_isolated_modules(monkeypatch)
    world = build_world(tmp_path, "random_walk")
    develop_files, freeze_path, report, stdout, _ = run_both_stages(world, capsys)

    check_isolated_modules_absent()
    check_sealed_outputs(world, develop_files, freeze_path, report)
    check_report_fields(report, world)
    check_origin_accounting_by_hand(report)

    passed = gate_by_name(report)
    assert passed["test_period_days"] and passed["eligible_locations"]
    assert passed["events_above_100_at_3h"]
    assert passed["relative_mae_reduction_vs_persistence"] is False
    assert report["gate"]["outcome"] == "FAIL"
    assert "gate outcome: FAIL" in stdout
    # The measured reduction is far below the lowest threshold (5 percent).
    reductions = [i["point"] for i in report["intervals"] if i["location"] is None]
    assert max(reductions) < 0.05
