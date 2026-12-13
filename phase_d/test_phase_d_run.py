"""Sealing and refusal tests for phase_d.run (task 9.4).

Every scenario is built in pytest's tmp_path:

    <world>/repo/      a fake "repo root": phase_d/preregistration.json,
                       phase_d/candidates/*.json, data/manifest.json and
                       (after the develop stage) phase_d/freeze.json
    <world>/outside/   the dataset file, outside the fake repository
    <world>/out/       every report written by the stages

Git is replaced by ``FakeGit``: a runner whose tracked and modified state per
path the test controls. It answers ``rev-parse --show-toplevel`` and
``rev-parse HEAD``; any other command fails the test. The real runner of
phase_d.repo_state is also replaced by one that fails the test, so no real Git
call can happen. No network is used.

Instrumentation (monkeypatched names in phase_d.run and phase_d.splits):
``load_observations``, ``SealedPeriods.test`` and ``issue_test_stage_token`` are
wrapped. In every refusal scenario they fail the test immediately when called
("test-data accessor fails immediately"); in the develop scenario the last two
are armed. Guard functions are wrapped to record the call order.

Synthetic data only; nothing here says anything about model quality.
"""

from __future__ import annotations

import ast
import builtins
import hashlib
import json
import os
import pathlib
import re
import shutil
from dataclasses import fields as dataclass_fields
from pathlib import Path

import numpy as np
import pytest

from phase_d import repo_state
from phase_d import run as run_mod
from phase_d.config import load_freeze, load_preregistration
from phase_d.errors import PreregistrationError
from phase_d.phase_d_support import FIELDS, build_observations, to_csv_text
from phase_d.selection import CandidateValidation
from phase_d.splits import SealedPeriods, TestStageToken

HEAD = "0123456789abcdef0123456789abcdef01234567"
FAKE_HASH_1 = "f" * 64
FAKE_HASH_2 = "e" * 64

CANDIDATES = {
    "ridge_ar": {
        "us_aqi_lags_hours": [0, 1, 2],
        "pollutants_at_origin": ["pm2_5"],
        "weather_at_origin": [],
        "hour_of_day": True,
    },
    "ridge_mid": {
        "us_aqi_lags_hours": [0, 1, 3],
        "pollutants_at_origin": ["pm2_5", "ozone"],
        "weather_at_origin": ["temperature_2m"],
        "hour_of_day": True,
    },
    "ridge_wide": {
        "us_aqi_lags_hours": [0, 1, 2, 6],
        "pollutants_at_origin": ["pm2_5", "pm10"],
        "weather_at_origin": ["temperature_2m", "wind_speed_10m"],
        "hour_of_day": False,
    },
}

N_HOURS = 312  # 2024-01-01T00 .. 2024-01-13T23
ACCESSOR_LABELS = ("issue_test_stage_token", "SealedPeriods.test")
TEST_ARMED_LABELS = ("load_observations", *ACCESSOR_LABELS)


# ---------------------------------------------------------------------------
# Fake Git
# ---------------------------------------------------------------------------


def _key(path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


class FakeGit:
    """Git runner with a controllable tracked/modified state per path."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.tracked: set = set()
        self.modified: set = set()
        self.calls: list = []

    def track(self, *paths) -> None:
        for p in paths:
            self.tracked.add(_key(p))

    def untrack(self, path) -> None:
        self.tracked.discard(_key(path))

    def modify(self, path) -> None:
        self.modified.add(_key(path))

    def commit_all(self) -> None:
        self.tracked.clear()
        self.modified.clear()
        for p in self.root.rglob("*"):
            if p.is_file():
                self.track(p)

    def __call__(self, args, cwd):
        args = list(args)
        self.calls.append(args)
        if args == ["rev-parse", "--show-toplevel"]:
            return 0, str(self.root) + "\n"
        if args == ["rev-parse", "HEAD"]:
            return 0, HEAD + "\n"
        if args[:3] == ["ls-files", "--error-unmatch", "--"] and len(args) == 4:
            return (0, "") if _key(args[3]) in self.tracked else (1, "")
        if args[:4] == ["diff", "--quiet", "HEAD", "--"] and len(args) == 5:
            return (1, "") if _key(args[4]) in self.modified else (0, "")
        raise AssertionError(f"unexpected Git command in a test: {args}")


def _no_real_git(args, cwd):
    raise AssertionError(f"the real Git runner must never be used: {list(args)}")


@pytest.fixture(autouse=True)
def _forbid_real_git(monkeypatch):
    monkeypatch.setattr(repo_state, "_runner", _no_real_git)


# ---------------------------------------------------------------------------
# World builder
# ---------------------------------------------------------------------------


def sha_of(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def edit_json(path: Path, fn) -> None:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    fn(data)
    write_json(Path(path), data)


def append_newline(path: Path) -> None:
    """Change the bytes (so the sha256 changes) but keep the JSON valid."""
    Path(path).write_bytes(Path(path).read_bytes() + b"\n")


def make_prereg(dataset_sha: str) -> dict:
    return {
        "schema_version": 1,
        "approved_on": "2025-01-15",
        "dataset": {"id": "synthetic-run-test", "sha256": dataset_sha, "review_approved": True},
        "target": {"variable": "us_aqi", "horizons_hours": [1, 3, 6]},
        "ground_truth": {
            "method": "published_value",
            "table_version": "published-value-synthetic",
            "averaging": {},
            "min_valid_hours": {},
        },
        "splits": {
            "train": ["2024-01-01T00:00:00Z", "2024-01-04T23:00:00Z"],
            "validation": ["2024-01-06T00:00:00Z", "2024-01-08T23:00:00Z"],
            "test": ["2024-01-10T00:00:00Z", "2024-01-12T23:00:00Z"],
            "embargo_hours": 24,
        },
        "origins": {
            "exclusion_reason_order": [
                "origin_aqi_missing",
                "ground_truth_missing",
                "feature_missing",
            ],
            "missing_value_rule": "exclude_origin",
        },
        "clipping": {"min": 0, "max": 500},
        "bootstrap": {"block_days": 1, "resamples": 50, "seed": 5},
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
            "test_days_min": 1,
            "eligible_location_days_min": 2,
            "eligible_locations_min": 1,
            "events_above_100_min_at_3h": 1,
        },
        "candidates": list(CANDIDATES),
    }


def candidate_file(name: str) -> dict:
    return {
        "name": name,
        "model": "ridge",
        "target_mode": "delta_from_persistence",
        "features": CANDIDATES[name],
        "alpha_grid": [0.1, 1.0, 10.0],
    }


def dataset_csv(perturb_test: bool = False) -> str:
    data = build_observations(n_locations=3, n_hours=N_HOURS, seed=7)
    if perturb_test:
        # Replace every row from 2024-01-09 on (embargo and Test_Period).
        mask = data["time"] >= np.datetime64("2024-01-09T00", "h")
        for name in FIELDS:
            data[name][mask] = 450.0 if name == "us_aqi" else 1.0
    return to_csv_text(data)


class World:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.repo = self.root / "repo"
        self.outside = self.root / "outside"
        self.out = self.root / "out"
        self.dataset = self.outside / "dataset.csv"
        self.prereg = self.repo / "phase_d" / "preregistration.json"
        self.cand_dir = self.repo / "phase_d" / "candidates"
        self.manifest = self.repo / "data" / "manifest.json"
        self.freeze = self.repo / "phase_d" / "freeze.json"
        self.git = FakeGit(self.repo)

    def cand(self, name: str) -> Path:
        return self.cand_dir / f"{name}.json"

    @property
    def selected(self) -> str:
        return json.loads(self.freeze.read_text(encoding="utf-8"))["selected_candidate"]

    @property
    def others(self) -> list:
        return [n for n in CANDIDATES if n != self.selected]

    def argv(self, stage: str, dataset=None) -> list:
        return [
            "--stage", stage,
            "--dataset", str(dataset if dataset is not None else self.dataset),
            "--repo-root", str(self.repo),
            "--out-dir", str(self.out),
        ]

    def kwargs(self, dataset=None) -> dict:
        return {
            "dataset": dataset if dataset is not None else self.dataset,
            "repo_root": self.repo,
            "out_dir": self.out,
            "runner": self.git,
        }

    def clone(self, dest: Path) -> "World":
        """Copy repo and dataset (not the reports); everything is 'committed'."""
        other = World(dest)
        shutil.copytree(self.repo, other.repo)
        shutil.copytree(self.outside, other.outside)
        other.git.commit_all()
        return other


def build_world(root: Path, perturb_test: bool = False) -> World:
    w = World(root)
    w.outside.mkdir(parents=True)
    w.dataset.write_bytes(dataset_csv(perturb_test).encode("utf-8"))
    ds_sha = sha_of(w.dataset)
    write_json(w.prereg, make_prereg(ds_sha))
    for name in CANDIDATES:
        write_json(w.cand(name), candidate_file(name))
    write_json(
        w.manifest,
        {
            "dataset_id": "synthetic-run-test",
            "source": "seeded synthetic fixture",
            "retrieval_date": "2025-01-01",
            "row_counts": {f"loc_{k}": N_HOURS for k in range(3)},
            "sha256": ds_sha,
        },
    )
    w.git.commit_all()
    return w


def develop_in_place(w: World) -> None:
    run_mod.run_develop(**w.kwargs())
    w.git.commit_all()  # freeze.json is committed before the test stage


@pytest.fixture(scope="module")
def pre_template(tmp_path_factory) -> World:
    """Fake repo before the develop stage (no freeze.json)."""
    return build_world(tmp_path_factory.mktemp("pre_template"))


@pytest.fixture(scope="module")
def post_template(tmp_path_factory, pre_template) -> World:
    """Fake repo after the develop stage, freeze.json written and committed."""
    w = pre_template.clone(tmp_path_factory.mktemp("post_template"))
    develop_in_place(w)
    return w


@pytest.fixture
def pre_world(pre_template, tmp_path) -> World:
    return pre_template.clone(tmp_path / "w")


@pytest.fixture
def world(post_template, tmp_path) -> World:
    return post_template.clone(tmp_path / "w")


# ---------------------------------------------------------------------------
# Instrumentation
# ---------------------------------------------------------------------------


class Spy:
    def __init__(self) -> None:
        self.events: list = []

    def log(self, name: str, *detail) -> None:
        self.events.append((name, detail))

    def names(self) -> list:
        return [n for n, _ in self.events]

    def count(self, name: str) -> int:
        return self.names().count(name)

    def details(self, name: str) -> list:
        return [d for n, d in self.events if n == name]

    def index(self, name: str, nth: int = 0) -> int:
        return [i for i, n in enumerate(self.names()) if n == name][nth]

    def assert_no_test_data_access(self, labels=TEST_ARMED_LABELS) -> None:
        for label in labels:
            assert self.count(label) == 0, f"{label} was called"
            assert self.count(label + "!") == 0, f"{label} was called"

    def assert_test_accessors_untouched(self) -> None:
        """The token and the Test_Period accessor were never reached (the data
        loader may legitimately run, as in the develop stage)."""
        self.assert_no_test_data_access(ACCESSOR_LABELS)


def _record(monkeypatch, spy, owner, attr, label, detail=None) -> None:
    original = getattr(owner, attr)

    def wrapper(*args, **kwargs):
        spy.log(label, *(detail(args, kwargs) if detail else ()))
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, attr, wrapper)


def _arm(monkeypatch, spy, owner, attr, label) -> None:
    def tripwire(*args, **kwargs):
        spy.log(label + "!")
        pytest.fail(f"test-data accessor fails immediately: {label} was called")

    monkeypatch.setattr(owner, attr, tripwire)


def instrument(monkeypatch, *, arm_load: bool, arm_token: bool = True, arm_test: bool = True) -> Spy:
    """Record guard calls; arm the Test_Period accessors to fail when reached."""
    spy = Spy()
    r = run_mod
    _record(monkeypatch, spy, r, "_peek_review_approved", "peek_review_approved")
    _record(monkeypatch, spy, r, "load_preregistration", "load_preregistration")
    _record(monkeypatch, spy, r, "assert_dataset_outside_repo", "assert_dataset_outside_repo")
    _record(monkeypatch, spy, r, "check_manifest", "check_manifest")
    _record(monkeypatch, spy, r, "assert_committed", "assert_committed",
            lambda a, k: ([Path(p) for p in a[0]],))
    _record(monkeypatch, spy, r, "load_freeze", "load_freeze")
    _record(monkeypatch, spy, r, "assert_hash", "assert_hash", lambda a, k: (Path(a[0]), a[1]))
    _record(monkeypatch, spy, r, "select_candidate", "select_candidate",
            lambda a, k: (a[0], a[1]))
    _record(monkeypatch, spy, r, "git_commit", "git_commit")
    _record(monkeypatch, spy, r, "fit_candidate", "fit_candidate")
    _record(monkeypatch, spy, r, "fit_ridge", "fit_ridge")
    if arm_load:
        _arm(monkeypatch, spy, r, "load_observations", "load_observations")
    else:
        _record(monkeypatch, spy, r, "load_observations", "load_observations")
    if arm_token:
        _arm(monkeypatch, spy, r, "issue_test_stage_token", "issue_test_stage_token")
    else:
        original_issue = r.issue_test_stage_token

        def issue(*args, **kwargs):
            token = original_issue(*args, **kwargs)
            spy.log("issue_test_stage_token", token)
            return token

        monkeypatch.setattr(r, "issue_test_stage_token", issue)
    if arm_test:
        _arm(monkeypatch, spy, SealedPeriods, "test", "SealedPeriods.test")
    else:
        _record(monkeypatch, spy, SealedPeriods, "test", "SealedPeriods.test",
                lambda a, k: (a[1],))
    return spy


@pytest.fixture
def armed(monkeypatch) -> Spy:
    """Refusal scenario: every test-data accessor and the loader fail the test."""
    return instrument(monkeypatch, arm_load=True)


def watch_file_access(monkeypatch, root: Path) -> list:
    """Record every file access below ``root`` (reads, opens, existence checks)."""
    seen: list = []
    prefix = os.path.normcase(str(Path(root).resolve()))

    def note(path, how):
        p = os.path.normcase(str(path))
        if p.startswith(prefix):
            seen.append((how, str(path)))

    real_open = builtins.open
    monkeypatch.setattr(
        builtins, "open",
        lambda file, *a, **k: (note(file, "open"), real_open(file, *a, **k))[1],
    )
    for attr in ("read_text", "read_bytes", "open", "is_file", "exists", "is_dir", "stat"):
        original = getattr(pathlib.Path, attr)

        def make(original=original, attr=attr):
            def wrapper(self, *a, **k):
                note(self, attr)
                return original(self, *a, **k)
            return wrapper

        monkeypatch.setattr(pathlib.Path, attr, make())
    return seen


# ---------------------------------------------------------------------------
# Helpers for refusal assertions
# ---------------------------------------------------------------------------


def refuse(w: World, stage: str, capsys, spy: Spy, *needles: str, dataset=None) -> str:
    """Run one stage through main(); it must exit 2 naming every needle, with
    no test-data access and no test report."""
    capsys.readouterr()
    code = run_mod.main(w.argv(stage, dataset), runner=w.git)
    err = capsys.readouterr().err
    assert code == 2, f"expected exit code 2, got {code}; stderr: {err}"
    for needle in needles:
        assert needle in err, f"{needle!r} not in stderr: {err}"
    spy.assert_no_test_data_access()
    assert not (w.out / "test.json").exists()
    assert not (w.out / "test.md").exists()
    return err


def refuse_test_stage(w: World, capsys, spy: Spy, *needles: str) -> str:
    return refuse(w, "test", capsys, spy, *needles)


# ---------------------------------------------------------------------------
# Positive control for the fixture itself (guards that refusals are not vacuous)
# ---------------------------------------------------------------------------


def test_template_world_is_consistent(world):
    """The unmodified world passes every guard, so each refusal below is caused
    by exactly one mutation."""
    pre = load_preregistration(world.prereg)
    freeze = load_freeze(world.freeze)
    assert pre.dataset.sha256 == sha_of(world.dataset) == freeze.dataset_sha256
    assert json.loads(world.manifest.read_text(encoding="utf-8"))["sha256"] == sha_of(world.dataset)
    assert freeze.preregistration_sha256 == sha_of(world.prereg)
    assert freeze.manifest_sha256 == sha_of(world.manifest)
    assert set(freeze.candidate_config_sha256) == set(CANDIDATES)
    for name in CANDIDATES:
        assert freeze.candidate_config_sha256[name] == sha_of(world.cand(name))
    assert world.dataset.resolve().parent != world.repo
    assert world.repo not in world.dataset.resolve().parents


# ---------------------------------------------------------------------------
# Stage argument: rejected (exit 2) before any file is read
# ---------------------------------------------------------------------------


def _stage_arg_case(world, monkeypatch, capsys, argv_stage_part: list) -> str:
    spy = instrument(monkeypatch, arm_load=True)
    seen = watch_file_access(monkeypatch, world.root)
    argv = argv_stage_part + [
        "--dataset", str(world.dataset),
        "--repo-root", str(world.repo),
        "--out-dir", str(world.out),
    ]
    capsys.readouterr()
    code = run_mod.main(argv, runner=world.git)
    err = capsys.readouterr().err
    assert code == 2, err
    assert seen == [], f"files were accessed before the stage was rejected: {seen}"
    assert spy.events == [], f"a guard or data function ran: {spy.names()}"
    assert world.git.calls == []
    return err


def test_stage_argument_missing_is_rejected_before_any_file_is_read(world, monkeypatch, capsys):
    err = _stage_arg_case(world, monkeypatch, capsys, [])
    assert "--stage" in err


def test_stage_argument_unknown_is_rejected_before_any_file_is_read(world, monkeypatch, capsys):
    err = _stage_arg_case(world, monkeypatch, capsys, ["--stage", "validate"])
    assert "unknown" in err


def test_stage_argument_comma_list_develop_test_is_rejected_before_any_file_is_read(
    world, monkeypatch, capsys
):
    err = _stage_arg_case(world, monkeypatch, capsys, ["--stage", "develop,test"])
    assert "develop,test" in err


def test_stage_argument_repeated_develop_and_test_is_rejected_before_any_file_is_read(
    world, monkeypatch, capsys
):
    err = _stage_arg_case(
        world, monkeypatch, capsys, ["--stage", "develop", "--stage", "test"]
    )
    assert "one --stage" in err


# ---------------------------------------------------------------------------
# Approved dataset, dataset hash, dataset location
# ---------------------------------------------------------------------------

NO_APPROVED = "no Approved_Dataset exists"


def _set_review_false(data):
    data["dataset"]["review_approved"] = False


def _drop_review(data):
    del data["dataset"]["review_approved"]


def test_review_approved_false_is_refused_in_develop_stage(pre_world, armed, capsys):
    edit_json(pre_world.prereg, _set_review_false)
    refuse(pre_world, "develop", capsys, armed, NO_APPROVED)
    assert armed.count("load_preregistration") == 0  # refused at the first step


def test_review_approved_false_is_refused_in_test_stage(world, armed, capsys):
    edit_json(world.prereg, _set_review_false)
    refuse_test_stage(world, capsys, armed, NO_APPROVED)
    assert armed.count("load_preregistration") == 0


def test_review_approved_missing_is_refused_in_develop_stage(pre_world, armed, capsys):
    edit_json(pre_world.prereg, _drop_review)
    refuse(pre_world, "develop", capsys, armed, NO_APPROVED)


def test_review_approved_missing_is_refused_in_test_stage(world, armed, capsys):
    edit_json(world.prereg, _drop_review)
    refuse_test_stage(world, capsys, armed, NO_APPROVED)


def test_review_approved_must_be_exactly_true_not_a_truthy_string(world, armed, capsys):
    edit_json(world.prereg, lambda d: d["dataset"].update(review_approved="true"))
    refuse_test_stage(world, capsys, armed, NO_APPROVED)


def test_dataset_hash_mismatch_stops_before_parsing_in_develop_stage(pre_world, armed, capsys):
    pre_world.dataset.write_bytes(pre_world.dataset.read_bytes() + b"\n")
    refuse(pre_world, "develop", capsys, armed, "dataset hash mismatch", str(pre_world.dataset))
    assert armed.count("load_observations") == 0


def test_dataset_hash_mismatch_stops_before_parsing_in_test_stage(world, armed, capsys):
    world.dataset.write_bytes(world.dataset.read_bytes() + b"\n")
    refuse_test_stage(world, capsys, armed, "dataset hash mismatch", str(world.dataset))
    assert armed.count("load_observations") == 0


def test_dataset_inside_the_work_tree_is_refused_in_develop_stage(pre_world, armed, capsys):
    inside = pre_world.repo / "data" / "raw" / "dataset.csv"
    inside.parent.mkdir(parents=True)
    shutil.copy(pre_world.dataset, inside)
    refuse(pre_world, "develop", capsys, armed, "outside the Git work tree", dataset=inside)


def test_dataset_inside_the_work_tree_is_refused_in_test_stage(world, armed, capsys):
    inside = world.repo / "data" / "raw" / "dataset.csv"
    inside.parent.mkdir(parents=True)
    shutil.copy(world.dataset, inside)
    err = refuse(world, "test", capsys, armed, "outside the Git work tree", dataset=inside)
    assert str(inside) in err


# ---------------------------------------------------------------------------
# Test stage: freeze.json
# ---------------------------------------------------------------------------


def test_test_stage_refuses_missing_freeze_file(world, armed, capsys):
    world.freeze.unlink()
    refuse_test_stage(world, capsys, armed, "protected file is missing", str(world.freeze))


def test_test_stage_refuses_untracked_freeze_file(world, armed, capsys):
    world.git.untrack(world.freeze)
    refuse_test_stage(world, capsys, armed, "not tracked by Git", str(world.freeze))


def test_test_stage_refuses_modified_freeze_file(world, armed, capsys):
    world.git.modify(world.freeze)
    refuse_test_stage(world, capsys, armed, "differs from the committed version", str(world.freeze))


# ---------------------------------------------------------------------------
# Test stage: preregistration.json
# ---------------------------------------------------------------------------


def test_test_stage_refuses_missing_preregistration(world, armed, capsys):
    world.prereg.unlink()
    refuse_test_stage(world, capsys, armed, str(world.prereg))


def test_test_stage_refuses_untracked_preregistration(world, armed, capsys):
    world.git.untrack(world.prereg)
    refuse_test_stage(world, capsys, armed, "not tracked by Git", str(world.prereg))


def test_test_stage_refuses_modified_preregistration(world, armed, capsys):
    world.git.modify(world.prereg)
    refuse_test_stage(world, capsys, armed, "differs from the committed version", str(world.prereg))


def test_test_stage_refuses_preregistration_hash_different_from_freeze_record(world, armed, capsys):
    append_newline(world.prereg)  # Git state stays clean: the hash check must fire
    refuse_test_stage(world, capsys, armed, "sha256 mismatch", str(world.prereg))
    assert armed.count("assert_committed") == 1
    assert armed.count("assert_hash") >= 1


# ---------------------------------------------------------------------------
# Test stage: Selected_Candidate configuration
# ---------------------------------------------------------------------------


def test_test_stage_refuses_missing_selected_candidate_config(world, armed, capsys):
    path = world.cand(world.selected)
    path.unlink()
    refuse_test_stage(world, capsys, armed, "protected file is missing", str(path))


def test_test_stage_refuses_untracked_selected_candidate_config(world, armed, capsys):
    path = world.cand(world.selected)
    world.git.untrack(path)
    refuse_test_stage(world, capsys, armed, "not tracked by Git", str(path))


def test_test_stage_refuses_modified_selected_candidate_config(world, armed, capsys):
    path = world.cand(world.selected)
    world.git.modify(path)
    refuse_test_stage(world, capsys, armed, "differs from the committed version", str(path))


def test_test_stage_refuses_selected_candidate_config_hash_different_from_freeze_record(
    world, armed, capsys
):
    path = world.cand(world.selected)
    append_newline(path)
    refuse_test_stage(world, capsys, armed, "sha256 mismatch", str(path))


# ---------------------------------------------------------------------------
# Test stage: every OTHER registered candidate configuration
# ---------------------------------------------------------------------------


def _for_each_other(world, tmp_path, action) -> None:
    assert len(world.others) == len(CANDIDATES) - 1 >= 1
    for name in world.others:
        w = world.clone(tmp_path / f"other_{name}")
        action(w, name)


def test_test_stage_refuses_missing_other_candidate_config(world, tmp_path, armed, capsys):
    def action(w, name):
        w.cand(name).unlink()
        refuse_test_stage(w, capsys, armed, "protected file is missing", str(w.cand(name)))

    _for_each_other(world, tmp_path, action)


def test_test_stage_refuses_untracked_other_candidate_config(world, tmp_path, armed, capsys):
    def action(w, name):
        w.git.untrack(w.cand(name))
        refuse_test_stage(w, capsys, armed, "not tracked by Git", str(w.cand(name)))

    _for_each_other(world, tmp_path, action)


def test_test_stage_refuses_modified_other_candidate_config(world, tmp_path, armed, capsys):
    def action(w, name):
        w.git.modify(w.cand(name))
        refuse_test_stage(
            w, capsys, armed, "differs from the committed version", str(w.cand(name))
        )

    _for_each_other(world, tmp_path, action)


def test_test_stage_refuses_other_candidate_config_hash_different_from_freeze_record(
    world, tmp_path, armed, capsys
):
    def action(w, name):
        append_newline(w.cand(name))
        refuse_test_stage(w, capsys, armed, "sha256 mismatch", str(w.cand(name)))

    _for_each_other(world, tmp_path, action)


# ---------------------------------------------------------------------------
# Test stage: data/manifest.json
# ---------------------------------------------------------------------------


def test_manifest_path_is_data_manifest_json_relative_to_the_repo_root(world):
    assert world.manifest == world.repo / "data" / "manifest.json"
    assert run_mod.MANIFEST_PATH == "data/manifest.json"
    paths = run_mod._resolve_paths(world.dataset, None, None, None, None, None, world.repo)
    assert paths.manifest == world.manifest


def test_test_stage_refuses_missing_manifest(world, armed, capsys):
    world.manifest.unlink()
    refuse_test_stage(world, capsys, armed, "manifest file not found", str(world.manifest))


def test_test_stage_refuses_untracked_manifest(world, armed, capsys):
    world.git.untrack(world.manifest)
    refuse_test_stage(world, capsys, armed, "not tracked by Git", str(world.manifest))


def test_test_stage_refuses_modified_manifest(world, armed, capsys):
    world.git.modify(world.manifest)
    refuse_test_stage(world, capsys, armed, "differs from the committed version", str(world.manifest))


def test_test_stage_refuses_manifest_hash_different_from_freeze_record(world, armed, capsys):
    append_newline(world.manifest)  # still valid JSON, same dataset sha256 inside
    refuse_test_stage(world, capsys, armed, "sha256 mismatch", str(world.manifest))


# ---------------------------------------------------------------------------
# Identity refusals: dataset sha256 across dataset file, pre-registration,
# manifest and freeze file (each pair)
# ---------------------------------------------------------------------------


def _set_prereg_dataset_sha(w, value):
    edit_json(w.prereg, lambda d: d["dataset"].update(sha256=value))


def _set_manifest_sha(w, value):
    edit_json(w.manifest, lambda d: d.update(sha256=value))


def _set_freeze_dataset_sha(w, value):
    edit_json(w.freeze, lambda d: d.update(dataset_sha256=value))


def refreeze_hashes(w: World) -> None:
    """Make the freeze record equal to the current prereg, candidate and
    manifest files, so only the intended mismatch remains."""

    def sync(d):
        d["preregistration_sha256"] = sha_of(w.prereg)
        d["manifest_sha256"] = sha_of(w.manifest)
        for name in d["candidate_config_sha256"]:
            if w.cand(name).exists():
                d["candidate_config_sha256"][name] = sha_of(w.cand(name))

    edit_json(w.freeze, sync)


def test_dataset_sha256_differs_between_dataset_file_and_preregistration(world, armed, capsys):
    _set_prereg_dataset_sha(world, FAKE_HASH_1)
    refreeze_hashes(world)
    refuse_test_stage(world, capsys, armed, "dataset hash mismatch", str(world.prereg))


def test_dataset_sha256_differs_between_dataset_file_and_manifest(world, armed, capsys):
    _set_manifest_sha(world, FAKE_HASH_1)
    refreeze_hashes(world)
    refuse_test_stage(world, capsys, armed, "dataset hash mismatch", str(world.manifest))


def test_dataset_sha256_differs_between_dataset_file_and_freeze_file(world, armed, capsys):
    _set_freeze_dataset_sha(world, FAKE_HASH_1)
    refuse_test_stage(world, capsys, armed, "dataset hash mismatch", str(world.freeze))
    assert armed.count("assert_committed") == 1  # reached the freeze comparison


def test_dataset_sha256_differs_between_preregistration_and_manifest(world, armed, capsys):
    _set_prereg_dataset_sha(world, FAKE_HASH_1)
    _set_manifest_sha(world, FAKE_HASH_2)
    refreeze_hashes(world)
    refuse_test_stage(world, capsys, armed, "dataset hash mismatch")


def test_dataset_sha256_differs_between_preregistration_and_freeze_file(world, armed, capsys):
    _set_prereg_dataset_sha(world, FAKE_HASH_1)
    _set_freeze_dataset_sha(world, FAKE_HASH_2)
    refreeze_hashes(world)
    refuse_test_stage(world, capsys, armed, "dataset hash mismatch")


def test_dataset_sha256_differs_between_manifest_and_freeze_file(world, armed, capsys):
    _set_manifest_sha(world, FAKE_HASH_1)
    _set_freeze_dataset_sha(world, FAKE_HASH_2)
    refreeze_hashes(world)
    refuse_test_stage(world, capsys, armed, "dataset hash mismatch")


def test_dataset_sha256_all_four_sources_must_agree_even_when_dataset_file_changed(
    world, armed, capsys
):
    """A changed dataset file against three agreeing records is refused too."""
    world.dataset.write_bytes(world.dataset.read_bytes() + b"\n")
    refuse_test_stage(world, capsys, armed, "dataset hash mismatch")


# ---------------------------------------------------------------------------
# Identity refusals: selected candidate
# ---------------------------------------------------------------------------


def test_selected_name_not_in_preregistration_candidate_list_is_refused(world, armed, capsys):
    def ghost(d):
        sel = d["selected_candidate"]
        d["selected_candidate"] = "ridge_ghost"
        d["candidate_config_sha256"]["ridge_ghost"] = "d" * 64
        d["validation_results"]["ridge_ghost"] = dict(d["validation_results"][sel])

    edit_json(world.freeze, ghost)
    refuse_test_stage(world, capsys, armed, "ridge_ghost", "not in the pre-registration")


def test_selected_name_differing_from_name_inside_its_config_file_is_refused(world, armed, capsys):
    path = world.cand(world.selected)
    edit_json(path, lambda d: d.update(name="renamed_candidate"))
    refreeze_hashes(world)  # hashes consistent: only the name check can fire
    refuse_test_stage(world, capsys, armed, "renamed_candidate", str(path))
    assert armed.count("select_candidate") == 0


def test_rerunning_select_candidate_on_stored_validation_results_giving_other_name_is_refused(
    world, armed, capsys
):
    selected = world.selected

    def tamper(d):
        for name, res in d["validation_results"].items():
            res["invalid_count"] = 0
            level = 50.0 if name == selected else 1.0
            res["mae_by_horizon"] = {"1": level, "3": level, "6": level}

    edit_json(world.freeze, tamper)  # hashes of the other files are untouched
    refuse_test_stage(world, capsys, armed, "re-applying the selection rule", selected)
    assert armed.count("select_candidate") == 1


@pytest.mark.parametrize("key", ["freeze_sha256", "self_sha256", "sha256"])
def test_freeze_file_containing_a_hash_of_itself_is_rejected_by_the_loader(world, armed, capsys, key):
    edit_json(world.freeze, lambda d: d.update({key: "a" * 64}))
    with pytest.raises(PreregistrationError, match="unexpected key"):
        load_freeze(world.freeze)
    refuse_test_stage(world, capsys, armed, "unexpected key", key)


# ---------------------------------------------------------------------------
# Positive control and documented guard order
# ---------------------------------------------------------------------------


def test_positive_control_develop_then_test_succeed_in_documented_guard_order(
    pre_world, monkeypatch
):
    spy = instrument(monkeypatch, arm_load=False, arm_token=False, arm_test=False)
    w = pre_world

    dev = run_mod.run_develop(**w.kwargs())
    assert dev["stage"] == "develop"
    w.git.commit_all()  # freeze.json is committed between the two invocations
    assert spy.count("issue_test_stage_token") == 0
    assert spy.count("SealedPeriods.test") == 0
    spy.log("--- test stage ---")
    marker = spy.index("--- test stage ---")

    result = run_mod.run_test(**w.kwargs())
    assert result["stage"] == "test"
    assert result["outcome"] in ("PASS", "FAIL", "INCONCLUSIVE")
    assert result["selected_candidate"] == w.selected

    names = spy.names()[marker + 1:]
    cands = [w.cand(n) for n in load_preregistration(w.prereg).candidates]
    protected = [w.prereg, *cands, w.manifest, w.freeze]

    expected = [
        "peek_review_approved",
        "load_preregistration",
        "assert_dataset_outside_repo",
        "check_manifest",
        "assert_committed",
        "load_freeze",
        "assert_hash",  # preregistration
        *(["assert_hash"] * len(cands)),
        "assert_hash",  # manifest
        "select_candidate",
        "git_commit",
        "load_observations",
        "issue_test_stage_token",
        "SealedPeriods.test",
    ]
    filtered = [n for n in names if n in set(expected)]
    assert filtered == expected, filtered

    # assert_committed covers every protected file, freeze.json included, once.
    committed = spy.details("assert_committed")
    assert len(committed) == 2  # develop call, then test call
    assert committed[1] == ([*protected],)
    # develop's call names no freeze.json (it does not exist yet)
    assert w.freeze not in committed[0][0]

    # assert_hash order: preregistration, each candidate in registered order, manifest.
    test_hash_calls = [d[0] for d in spy.details("assert_hash")]
    assert test_hash_calls == [w.prereg, *cands, w.manifest]

    # Every protected-file / Git / hash / identity check precedes the token and the accessor.
    token_at = names.index("issue_test_stage_token")
    accessor_at = names.index("SealedPeriods.test")
    for guard in (
        "peek_review_approved", "load_preregistration", "assert_dataset_outside_repo",
        "check_manifest", "assert_committed", "load_freeze", "assert_hash",
        "select_candidate", "git_commit",
    ):
        last = max(i for i, n in enumerate(names) if n == guard)
        assert last < token_at < accessor_at, guard
    assert names.index("load_observations") < token_at

    # The token is created exactly once and is the one the accessor receives.
    tokens = spy.details("issue_test_stage_token")
    assert len(tokens) == 1 and isinstance(tokens[0][0], TestStageToken)
    assert spy.count("SealedPeriods.test") == 1
    assert spy.details("SealedPeriods.test")[0][0] is tokens[0][0]

    # Only the Selected_Candidate is refit in the test stage (3 horizons); no
    # candidate-selection fit and no second select_candidate after the token.
    test_names = names
    assert test_names.count("fit_candidate") == 0
    assert test_names.count("fit_ridge") == 3

    assert (w.out / "test.json").is_file() and (w.out / "test.md").is_file()
    assert (w.out / "develop.json").is_file()


def test_positive_control_main_returns_zero_for_both_stages_run_separately(pre_world, capsys):
    w = pre_world
    assert run_mod.main(w.argv("develop"), runner=w.git) == 0
    w.git.commit_all()
    assert run_mod.main(w.argv("test"), runner=w.git) == 0
    out = capsys.readouterr().out
    assert "develop complete" in out and "test complete" in out
    assert "gate outcome:" in out


def test_test_stage_documented_guards_all_run_before_the_data_is_loaded(world, monkeypatch):
    spy = instrument(monkeypatch, arm_load=False, arm_token=False, arm_test=False)
    run_mod.run_test(**world.kwargs())
    names = spy.names()
    first_data = names.index("load_observations")
    for guard in ("assert_committed", "load_freeze", "assert_hash", "select_candidate"):
        assert max(i for i, n in enumerate(names) if n == guard) < first_data


# ---------------------------------------------------------------------------
# Development stage
# ---------------------------------------------------------------------------


def test_develop_completes_with_test_accessor_and_token_armed_to_fail(pre_world, monkeypatch):
    spy = instrument(monkeypatch, arm_load=False)  # token and SealedPeriods.test armed
    result = run_mod.run_develop(**pre_world.kwargs())
    assert result["stage"] == "develop"
    assert spy.count("load_observations") == 1  # data loaded, but never the Test_Period
    spy.assert_test_accessors_untouched()
    assert pre_world.freeze.is_file()
    load_freeze(pre_world.freeze)  # the written file satisfies the loader


def test_develop_never_creates_the_token_or_calls_the_test_accessor(pre_world, monkeypatch):
    spy = instrument(monkeypatch, arm_load=False)
    run_mod.main(pre_world.argv("develop"), runner=pre_world.git)
    assert spy.count("issue_test_stage_token") == 0
    assert spy.count("issue_test_stage_token!") == 0
    assert spy.count("SealedPeriods.test") == 0
    assert spy.count("SealedPeriods.test!") == 0


def test_develop_writes_no_test_metric_or_test_report(pre_world, monkeypatch):
    instrument(monkeypatch, arm_load=False)
    run_mod.run_develop(**pre_world.kwargs())
    written = sorted(p.name for p in pre_world.out.iterdir())
    assert written == ["develop.json", "develop.md"]
    for p in pre_world.root.rglob("*"):
        assert p.name not in ("test.json", "test.md"), p
    report = json.loads((pre_world.out / "develop.json").read_text(encoding="utf-8"))
    assert "test" not in report
    text = json.dumps(report)
    assert '"test"' not in text, "a 'test' entry exists in the develop report"


def test_develop_calls_select_candidate_with_validation_results_only(pre_world, monkeypatch):
    spy = instrument(monkeypatch, arm_load=False)
    result = run_mod.run_develop(**pre_world.kwargs())

    calls = spy.details("select_candidate")
    assert len(calls) == 1
    mapping, rule = calls[0]
    pre = load_preregistration(pre_world.prereg)
    assert rule == pre.selection
    assert set(mapping) == set(CANDIDATES)
    expected_fields = {"name", "feature_count", "mae_by_horizon", "invalid_count"}
    for name, value in mapping.items():
        assert type(value) is CandidateValidation
        assert value.name == name
        assert {f.name for f in dataclass_fields(value)} == expected_fields
        assert set(value.mae_by_horizon) == {1, 3, 6}
        assert all(np.isfinite(v) for v in value.mae_by_horizon.values())
    # What was passed is what was stored in the freeze file and returned.
    assert result["validation_results"] == mapping
    frozen = load_freeze(pre_world.freeze)
    assert frozen.selected_candidate == result["selected_candidate"]
    for name, value in mapping.items():
        stored = frozen.validation_results[name]
        assert stored["mae_by_horizon"] == {str(h): value.mae_by_horizon[h] for h in (1, 3, 6)}
        assert stored["feature_count"] == value.feature_count
        assert stored["invalid_count"] == value.invalid_count
    # develop fits every registered candidate; select_candidate ran after all fits.
    assert spy.count("fit_candidate") == len(CANDIDATES)
    assert spy.index("select_candidate") > max(
        i for i, n in enumerate(spy.names()) if n == "fit_candidate"
    )


def test_develop_validation_results_do_not_depend_on_test_period_rows(
    pre_world, tmp_path_factory, monkeypatch
):
    """Replacing every row from the embargo onward (the Test_Period) with wild
    values changes nothing that develop computes."""
    other = build_world(tmp_path_factory.mktemp("perturbed"), perturb_test=True)
    assert sha_of(other.dataset) != sha_of(pre_world.dataset)
    instrument(monkeypatch, arm_load=False)
    base = run_mod.run_develop(**pre_world.kwargs())
    perturbed = run_mod.run_develop(**other.kwargs())
    assert base["selected_candidate"] == perturbed["selected_candidate"]
    assert base["validation_results"] == perturbed["validation_results"]
    a = json.loads(pre_world.freeze.read_text(encoding="utf-8"))
    b = json.loads(other.freeze.read_text(encoding="utf-8"))
    assert a["validation_results"] == b["validation_results"]
    assert a["tuned_alpha"] == b["tuned_alpha"]


@pytest.mark.parametrize("kind", ["untracked", "modified"])
def test_develop_refuses_preregistration_that_is_not_clean_before_loading_data(
    pre_world, armed, capsys, kind
):
    (pre_world.git.untrack if kind == "untracked" else pre_world.git.modify)(pre_world.prereg)
    needle = "not tracked by Git" if kind == "untracked" else "differs from the committed version"
    refuse(pre_world, "develop", capsys, armed, needle, str(pre_world.prereg))
    assert armed.count("load_observations") == 0
    assert not pre_world.freeze.exists()
    assert not pre_world.out.exists() or not any(pre_world.out.iterdir())


@pytest.mark.parametrize("kind", ["untracked", "modified"])
@pytest.mark.parametrize("name", list(CANDIDATES))
def test_develop_refuses_candidate_config_that_is_not_clean_before_loading_data(
    pre_world, armed, capsys, kind, name
):
    path = pre_world.cand(name)
    (pre_world.git.untrack if kind == "untracked" else pre_world.git.modify)(path)
    needle = "not tracked by Git" if kind == "untracked" else "differs from the committed version"
    refuse(pre_world, "develop", capsys, armed, needle, str(path))
    assert armed.count("load_observations") == 0
    assert not pre_world.freeze.exists()


@pytest.mark.parametrize("kind", ["untracked", "modified"])
def test_develop_refuses_manifest_that_is_not_clean_before_loading_data(
    pre_world, armed, capsys, kind
):
    (pre_world.git.untrack if kind == "untracked" else pre_world.git.modify)(pre_world.manifest)
    needle = "not tracked by Git" if kind == "untracked" else "differs from the committed version"
    refuse(pre_world, "develop", capsys, armed, needle, str(pre_world.manifest))
    assert armed.count("load_observations") == 0


def test_develop_refuses_when_freeze_file_already_exists(pre_world, armed, capsys):
    pre_world.freeze.write_bytes(b'{"keep": "me"}\n')
    refuse(pre_world, "develop", capsys, armed, "freeze file already exists", str(pre_world.freeze))
    assert armed.count("load_observations") == 0  # refused before any data is parsed
    assert pre_world.freeze.read_bytes() == b'{"keep": "me"}\n'  # not overwritten
    assert not pre_world.out.exists() or not any(pre_world.out.iterdir())


def test_develop_refuses_to_overwrite_a_committed_freeze_file_from_an_earlier_run(
    world, armed, capsys
):
    before = world.freeze.read_bytes()
    refuse(world, "develop", capsys, armed, "freeze file already exists")
    assert armed.count("load_observations") == 0
    assert world.freeze.read_bytes() == before


# ---------------------------------------------------------------------------
# Source scan: no clock, no environment variables
# ---------------------------------------------------------------------------

RUN_SOURCE = Path(run_mod.__file__).read_text(encoding="utf-8")

FORBIDDEN_SOURCE_PATTERNS = [
    r"datetime\.now",
    r"\.today\(",
    r"time\.time",
    r"^\s*import\s+time\b",
    r"^\s*import\s+datetime\b",
    r"^\s*from\s+time\s+import",
    r"^\s*from\s+datetime\s+import",
    r"os\.environ",
    r"getenv",
]


@pytest.mark.parametrize("pattern", FORBIDDEN_SOURCE_PATTERNS)
def test_run_source_has_no_clock_or_environment_access_text_scan(pattern):
    hits = re.findall(pattern, RUN_SOURCE, flags=re.MULTILINE)
    assert hits == [], f"phase_d/run.py matches {pattern!r}"


def test_run_source_has_no_clock_or_environment_access_syntax_scan():
    tree = ast.parse(RUN_SOURCE)
    banned_modules = {"time", "datetime"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in banned_modules, alias.name
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] not in banned_modules, node.module
        elif isinstance(node, ast.Attribute):
            assert node.attr not in ("environ", "getenv", "now", "today", "utcnow"), node.attr
        elif isinstance(node, ast.Name):
            assert node.id not in ("environ", "getenv"), node.id
