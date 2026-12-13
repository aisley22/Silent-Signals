"""Property 11: Determinism.

**Validates: Requirements 11.2, 11.5**

For any dataset, configuration and seed, two runs on the same platform give
identical report content. Plain pytest with seeded synthetic datasets: both
stages run twice into different output directories with a fake Git runner (no
real Git, no network), and the report files must be byte-identical. Changing
only the bootstrap seed in the pre-registration may change only the bootstrap
values and what is derived from them.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from phase_d import run as run_module
from phase_d.phase_d_support import build_csv
from phase_d.run import run_develop, run_test

DATASET_SEEDS = (0, 1, 2)
COMMIT = "a" * 40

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
            "us_aqi_lags_hours": [0, 1, 2, 6],
            "pollutants_at_origin": ["pm2_5", "ozone"],
            "weather_at_origin": ["temperature_2m", "wind_speed_10m"],
            "hour_of_day": True,
        },
        "alpha_grid": [0.1, 1.0, 10.0, 100.0],
    },
}


# ------------------------------------------------------------------ builders


def make_prereg(dataset_sha: str, bootstrap_seed: int) -> dict:
    return {
        "schema_version": 1,
        "approved_on": "2025-01-15",
        "dataset": {"id": "synthetic-1", "sha256": dataset_sha, "review_approved": True},
        "target": {"variable": "us_aqi", "horizons_hours": [1, 3, 6]},
        "ground_truth": {
            "method": "published_value",
            "table_version": "synthetic",
            "averaging": {},
            "min_valid_hours": {},
        },
        "splits": {
            "train": ["2024-01-01T00:00:00Z", "2024-01-12T23:00:00Z"],
            "validation": ["2024-01-14T00:00:00Z", "2024-01-18T23:00:00Z"],
            "test": ["2024-01-20T00:00:00Z", "2024-01-28T23:00:00Z"],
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
        "bootstrap": {"block_days": 2, "resamples": 200, "seed": bootstrap_seed},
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
            "eligible_location_days_min": 5,
            "eligible_locations_min": 5,
            "events_above_100_min_at_3h": 50,
        },
        "candidates": ["ridge_ar", "ridge_full"],
    }


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def fake_git(repo: Path):
    """Fake runner: every file is tracked and clean; HEAD is a fixed commit."""

    def runner(args, cwd):
        args = list(args)
        if args[:1] == ["ls-files"]:
            return 0, ""
        if args[:3] == ["diff", "--quiet", "HEAD"]:
            return 0, ""
        if args == ["rev-parse", "HEAD"]:
            return 0, COMMIT + "\n"
        if args == ["rev-parse", "--show-toplevel"]:
            return 0, str(repo) + "\n"
        raise AssertionError(f"unexpected git call: {args}")

    return runner


class World:
    """A fake repository root plus a dataset file outside it."""

    def __init__(self, root: Path, dataset_seed: int, bootstrap_seed: int = 12345):
        self.root = root
        self.repo = root / "repo"
        self.repo.mkdir(parents=True)
        outside = root / "outside"
        outside.mkdir()
        self.dataset = outside / "dataset.csv"
        text = build_csv(n_locations=3, n_hours=28 * 24, seed=dataset_seed)
        self.dataset.write_bytes(text.encode("utf-8"))
        self.dataset_sha = hashlib.sha256(self.dataset.read_bytes()).hexdigest()
        self.prereg = self.repo / "phase_d" / "preregistration.json"
        self.manifest = self.repo / "data" / "manifest.json"
        self.candidates = self.repo / "phase_d" / "candidates"
        for name, cfg in CANDIDATES.items():
            write_json(self.candidates / f"{name}.json", cfg)
        write_json(
            self.manifest,
            {
                "dataset_id": "synthetic-1",
                "source": "synthetic",
                "retrieval_date": "2025-01-01",
                "row_counts": {"total": 3 * 28 * 24},
                "sha256": self.dataset_sha,
            },
        )
        self.set_bootstrap_seed(bootstrap_seed)
        self.runner = fake_git(self.repo)

    def set_bootstrap_seed(self, seed: int) -> None:
        write_json(self.prereg, make_prereg(self.dataset_sha, seed))

    def run(self, stage: str, tag: str) -> dict:
        """Run one stage with its own out dir and freeze path (named by ``tag``)."""
        out = self.root / f"out_{tag}"
        freeze = self.root / f"freeze_{tag}" / "freeze.json"
        func = run_develop if stage == "develop" else run_test
        result = func(
            self.dataset,
            prereg=self.prereg,
            out_dir=out,
            freeze=freeze,
            manifest=self.manifest,
            candidates_dir=self.candidates,
            repo_root=self.repo,
            runner=self.runner,
        )
        return {"result": result, "out": out, "freeze": freeze}

    def run_test_with(self, freeze: Path, tag: str) -> Path:
        out = self.root / f"out_{tag}"
        run_test(
            self.dataset,
            prereg=self.prereg,
            out_dir=out,
            freeze=freeze,
            manifest=self.manifest,
            candidates_dir=self.candidates,
            repo_root=self.repo,
            runner=self.runner,
        )
        return out


def read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def flatten(node, prefix=""):
    """Map every leaf of a JSON value to its path."""
    if isinstance(node, dict):
        out = {}
        for key in sorted(node):
            out.update(flatten(node[key], f"{prefix}/{key}"))
        return out
    if isinstance(node, list):
        out = {}
        for i, item in enumerate(node):
            out.update(flatten(item, f"{prefix}[{i}]"))
        return out
    return {prefix: node}


def differing_paths(a: dict, b: dict) -> set:
    fa, fb = flatten(a), flatten(b)
    assert set(fa) == set(fb), "report structure changed with the bootstrap seed"
    return {p for p in fa if fa[p] != fb[p]}


def is_bootstrap_dependent(path: str) -> bool:
    """Paths allowed to change when only the bootstrap seed changes."""
    if path.startswith("/provenance/") and (
        "preregistration_sha256" in path or "commit" in path
    ):
        # The pre-registration file changed, so its recorded hash changes.
        return "preregistration_sha256" in path
    if "/intervals" in path and re.search(r"/(ci_low|ci_high|seed)$", path):
        return True
    if path.startswith("/gate"):
        # Gate values derived from the bootstrap interval (rule on the CI bound).
        return "ci" in path.lower() or "rule" in path.lower() or "outcome" in path.lower() \
            or "reason" in path.lower() or "fail" in path.lower() or "pass" in path.lower()
    return False


# ----------------------------------------------------------------- the tests


@pytest.mark.parametrize("dataset_seed", DATASET_SEEDS)
def test_two_develop_and_test_runs_are_byte_identical(tmp_path, dataset_seed):
    world = World(tmp_path, dataset_seed)

    dev_a = world.run("develop", "dev_a")
    dev_b = world.run("develop", "dev_b")
    assert dev_a["out"] != dev_b["out"] and dev_a["freeze"] != dev_b["freeze"]
    for name in ("develop.json", "develop.md"):
        assert read_bytes(dev_a["out"] / name) == read_bytes(dev_b["out"] / name), name
    assert read_bytes(dev_a["freeze"]) == read_bytes(dev_b["freeze"])

    out_a = world.run_test_with(dev_a["freeze"], "test_a")
    out_b = world.run_test_with(dev_a["freeze"], "test_b")
    assert out_a != out_b
    for name in ("test.json", "test.md"):
        assert read_bytes(out_a / name) == read_bytes(out_b / name), name
        assert len(read_bytes(out_a / name)) > 0

    # The same inputs through the second freeze file give the same test report.
    out_c = world.run_test_with(dev_b["freeze"], "test_c")
    assert read_bytes(out_a / "test.json") == read_bytes(out_c / "test.json")


@pytest.mark.parametrize("dataset_seed", DATASET_SEEDS[:2])
def test_changing_only_the_bootstrap_seed_changes_only_bootstrap_values(tmp_path, dataset_seed):
    world = World(tmp_path, dataset_seed, bootstrap_seed=12345)
    dev1 = world.run("develop", "dev_s1")
    out1 = world.run_test_with(dev1["freeze"], "test_s1")

    # The pre-registration hash is frozen, so develop runs again with the new file.
    world.set_bootstrap_seed(777)
    dev2 = world.run("develop", "dev_s2")
    out2 = world.run_test_with(dev2["freeze"], "test_s2")

    # Develop does not use the bootstrap: only the pre-registration hash differs.
    d1 = json.loads(read_bytes(dev1["out"] / "develop.json"))
    d2 = json.loads(read_bytes(dev2["out"] / "develop.json"))
    changed = differing_paths(d1, d2)
    assert changed and all("preregistration_sha256" in p for p in changed), changed

    f1 = json.loads(read_bytes(dev1["freeze"]))
    f2 = json.loads(read_bytes(dev2["freeze"]))
    assert {k for k in f1 if f1[k] != f2[k]} == {"preregistration_sha256"}

    t1 = json.loads(read_bytes(out1 / "test.json"))
    t2 = json.loads(read_bytes(out2 / "test.json"))
    changed = differing_paths(t1, t2)
    unexpected = {p for p in changed if not is_bootstrap_dependent(p)}
    assert not unexpected, unexpected

    # Everything that does not depend on the bootstrap is identical.
    stable = [
        p for p in flatten(t1)
        if not is_bootstrap_dependent(p) and not p.startswith("/intervals")
    ]
    assert stable
    f_t1, f_t2 = flatten(t1), flatten(t2)
    assert all(f_t1[p] == f_t2[p] for p in stable if "preregistration_sha256" not in p)

    # The recorded seed changed, and so did at least one confidence bound.
    seeds1 = {v for p, v in flatten(t1).items() if p.endswith("/seed") and "/intervals" in p}
    seeds2 = {v for p, v in flatten(t2).items() if p.endswith("/seed") and "/intervals" in p}
    assert seeds1 == {12345} and seeds2 == {777}
    assert any(re.search(r"/(ci_low|ci_high)$", p) for p in changed)
    # Point estimates do not depend on the bootstrap.
    assert not any(p.endswith("/point") for p in changed)

    # Markdown also records the new seed.
    assert read_bytes(out1 / "test.md") != read_bytes(out2 / "test.md")


def test_reports_contain_no_timestamp(tmp_path):
    world = World(tmp_path, 0)
    dev = world.run("develop", "dev")
    out = world.run_test_with(dev["freeze"], "test")
    texts = [
        (dev["out"] / "develop.json").read_text(encoding="utf-8"),
        (dev["out"] / "develop.md").read_text(encoding="utf-8"),
        dev["freeze"].read_text(encoding="utf-8"),
        (out / "test.json").read_text(encoding="utf-8"),
        (out / "test.md").read_text(encoding="utf-8"),
    ]
    forbidden_keys = re.compile(
        r'"(generated_at|generated_on|created_at|timestamp|run_time|date|datetime|time)"'
    )
    for text in texts:
        assert not forbidden_keys.search(text)
    # The only date-times allowed are the pre-registered period bounds.
    allowed = re.compile(
        r"2024-01-(01T00:00:00|12T23:00:00|14T00:00:00|18T23:00:00|20T00:00:00|28T23:00:00)"
    )
    for text in texts:
        for found in re.findall(r"\b20\d\d-\d\d-\d\d[T ]\d\d:\d\d:\d\d", text):
            assert allowed.fullmatch(found), found


def test_run_module_has_no_clock_or_environment_access():
    source = Path(run_module.__file__).read_text(encoding="utf-8")
    code = "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("#")
    )
    # Strip the module docstring, which mentions the rule in prose.
    code = re.sub(r'^\s*""".*?"""', "", code, count=1, flags=re.S)
    for pattern in (
        r"\bimport\s+time\b",
        r"\bfrom\s+time\b",
        r"\bimport\s+datetime\b",
        r"\bfrom\s+datetime\b",
        r"\bimport\s+os\b",
        r"\bfrom\s+os\b",
        r"\bos\.environ\b",
        r"\bos\.getenv\b",
        r"\btime\.time\b",
        r"\bdatetime\.(now|utcnow|today)\b",
        r"\bdate\.today\b",
        r"\bperf_counter\b",
        r"\bgetenv\b",
        r"\benviron\b",
    ):
        assert not re.search(pattern, code), pattern
