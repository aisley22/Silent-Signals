"""Tests for phase_d.config. All fixture files are built in tmp_path."""

from __future__ import annotations

import copy
import json

import pytest

from phase_d import config
from phase_d.errors import PreregistrationError

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64


def complete_prereg() -> dict:
    return {
        "schema_version": 1,
        "approved_on": "2025-01-15",
        "dataset": {"id": "ds-1", "sha256": SHA_A, "review_approved": True},
        "target": {"variable": "us_aqi", "horizons_hours": [1, 3, 6]},
        "ground_truth": {
            "method": "published_value",
            "table_version": "epa-2024",
            "averaging": {},
            "min_valid_hours": {},
        },
        "splits": {
            "train": ["2023-01-01T00:00:00Z", "2023-12-31T00:00:00Z"],
            "validation": ["2024-01-02T00:00:00Z", "2024-06-30T00:00:00Z"],
            "test": ["2024-07-02T00:00:00Z", "2024-12-31T00:00:00Z"],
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
        "bootstrap": {"block_days": 7, "resamples": 10000, "seed": 12345},
        "selection": {
            "criterion": "validation_mean_mae",
            "tolerance": 1e-9,
            "tie_breakers": ["fewer_features", "lexicographic_name"],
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


def skeleton_prereg() -> dict:
    d = complete_prereg()
    d["approved_on"] = None
    d["dataset"] = {"id": "", "sha256": "", "review_approved": False}
    d["ground_truth"]["method"] = "published_value|computed"
    d["ground_truth"]["table_version"] = None
    d["splits"].update({"train": [], "validation": [], "test": []})
    d["bootstrap"]["seed"] = None
    return d


def write(tmp_path, name, data) -> str:
    p = tmp_path / name
    p.write_text(json.dumps(data), encoding="utf-8")
    return str(p)


def candidate_dict() -> dict:
    return {
        "name": "ridge_ar",
        "model": "ridge",
        "target_mode": "delta_from_persistence",
        "features": {
            "us_aqi_lags_hours": [0, 1, 2],
            "pollutants_at_origin": ["pm2_5"],
            "weather_at_origin": ["temperature_2m"],
            "hour_of_day": True,
        },
        "alpha_grid": [0.1, 1.0, 10.0],
    }


def freeze_dict() -> dict:
    return {
        "schema_version": 1,
        "selected_candidate": "ridge_ar",
        "preregistration_sha256": SHA_A,
        "candidate_config_sha256": {"ridge_ar": SHA_B, "ridge_full": SHA_C},
        "manifest_sha256": SHA_B,
        "dataset_sha256": SHA_C,
        "tuned_alpha": {"1": 1.0, "3": 10.0, "6": 0.1},
        "validation_results": {
            "ridge_ar": {"mae": {"1": 1.0, "3": 2.0, "6": 3.0}},
            "ridge_full": {"mae": {"1": 1.1, "3": 2.1, "6": 3.1}},
        },
        "develop_commit": "abcdef1234567",
    }


# ---------------------------------------------------------------- valid files

def test_valid_preregistration_loads(tmp_path):
    pre = config.load_preregistration(write(tmp_path, "p.json", complete_prereg()))
    assert pre.dataset.review_approved is True
    assert pre.approved_on == "2025-01-15"
    assert pre.horizons == (1, 3, 6)
    assert pre.candidates == ("ridge_ar", "ridge_full")
    assert pre.splits.train == ("2023-01-01T00:00:00Z", "2023-12-31T00:00:00Z")
    assert pre.clipping.min == 0 and pre.clipping.max == 500
    assert pre.bootstrap.block_days == 7
    assert pre.bootstrap.resamples == 10000
    assert pre.bootstrap.seed == 12345


def test_valid_candidate_loads(tmp_path):
    cand = config.load_candidate(write(tmp_path, "c.json", candidate_dict()))
    assert cand.name == "ridge_ar"
    assert cand.us_aqi_lags_hours == (0, 1, 2)
    assert cand.alpha_grid == (0.1, 1.0, 10.0)
    assert cand.feature_count == 3 + 1 + 1 + 1
    assert cand.feature_fields == ("us_aqi", "pm2_5", "temperature_2m")


def test_valid_freeze_loads(tmp_path):
    fr = config.load_freeze(write(tmp_path, "f.json", freeze_dict()))
    assert fr.selected_candidate == "ridge_ar"
    assert fr.tuned_alpha == {1: 1.0, 3: 10.0, 6: 0.1}
    assert set(fr.candidate_config_sha256) == {"ridge_ar", "ridge_full"}
    assert fr.develop_commit == "abcdef1234567"


# ------------------------------------------------------- thresholds: errors

def test_missing_threshold_rejected(tmp_path):
    keys = list(complete_prereg()["thresholds"])
    assert keys
    for key in keys:
        d = complete_prereg()
        del d["thresholds"][key]
        with pytest.raises(PreregistrationError):
            config.load_preregistration(write(tmp_path, "p.json", d))


def test_missing_thresholds_block_rejected_even_when_incomplete(tmp_path):
    d = skeleton_prereg()
    del d["thresholds"]
    with pytest.raises(PreregistrationError):
        config.load_preregistration(write(tmp_path, "p.json", d), allow_incomplete=True)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda t: t["relative_mae_reduction_min"].pop("3"),
        lambda t: t["relative_mae_reduction_min"].update({"3": "ten"}),
        lambda t: t["relative_mae_reduction_min"].update({"3": -0.1}),
        lambda t: t.update({"ci_lower_bound_min": "zero"}),
        lambda t: t.update({"ci_lower_bound_min": None}),
        lambda t: t.update({"not_worse_than_climatology": "yes"}),
        lambda t: t.update({"recall_above_100_max_drop_pp": -1}),
        lambda t: t["location_win_fraction_min"].update({"denominator": 0}),
        lambda t: t["location_win_fraction_min"].update({"numerator": 4}),
        lambda t: t.update({"invalid_forecasts_max": 0.5}),
        lambda t: t.update({"invalid_forecasts_max": -1}),
    ],
)
def test_malformed_threshold_rejected(tmp_path, mutate):
    d = complete_prereg()
    mutate(d["thresholds"])
    with pytest.raises(PreregistrationError):
        config.load_preregistration(write(tmp_path, "p.json", d))


def test_missing_data_requirement_rejected(tmp_path):
    d = complete_prereg()
    del d["data_requirements"]["events_above_100_min_at_3h"]
    with pytest.raises(PreregistrationError):
        config.load_preregistration(write(tmp_path, "p.json", d))


# --------------------------------------------------- approved values / rule

def test_approved_threshold_values(tmp_path):
    pre = config.load_preregistration(write(tmp_path, "p.json", complete_prereg()))
    t = pre.thresholds
    assert t.relative_mae_reduction_min == {1: 0.05, 3: 0.10, 6: 0.15}
    assert t.ci_lower_bound_min == 0
    assert t.not_worse_than_climatology is True
    assert t.recall_above_100_max_drop_pp == 2
    assert t.location_win_fraction_min == config.Fraction(2, 3)
    assert t.invalid_forecasts_max == 0
    dr = pre.data_requirements
    assert dr.test_days_min == 90
    assert dr.eligible_locations_min == 5
    assert dr.events_above_100_min_at_3h == 50


def test_selection_rule_fields(tmp_path):
    pre = config.load_preregistration(write(tmp_path, "p.json", complete_prereg()))
    assert pre.selection.tolerance == 1e-9
    assert pre.selection.tie_breakers == ("fewer_features", "lexicographic_name")
    assert pre.selection.criterion == "validation_mean_mae"


def test_tie_breakers_duplicates_or_empty_rejected(tmp_path):
    for bad in ([], ["a", "a"]):
        d = complete_prereg()
        d["selection"]["tie_breakers"] = bad
        with pytest.raises(PreregistrationError):
            config.load_preregistration(write(tmp_path, "p.json", d))


def test_negative_tolerance_rejected(tmp_path):
    d = complete_prereg()
    d["selection"]["tolerance"] = -1e-9
    with pytest.raises(PreregistrationError):
        config.load_preregistration(write(tmp_path, "p.json", d))


# ------------------------------------------------------- location-win count

@pytest.mark.parametrize("n,expected", [(5, 4), (6, 4), (7, 5)])
def test_required_location_wins(n, expected):
    frac = config.Fraction(2, 3)
    assert config.required_location_wins(n, frac) == expected
    assert config.required_location_wins(n, numerator=2, denominator=3) == expected


def test_required_location_wins_has_no_default():
    with pytest.raises(PreregistrationError):
        config.required_location_wins(5)


# ------------------------------------------------------------ loading modes

def test_default_mode_rejects_skeleton(tmp_path):
    with pytest.raises(PreregistrationError):
        config.load_preregistration(write(tmp_path, "p.json", skeleton_prereg()))


def test_allow_incomplete_accepts_skeleton(tmp_path):
    pre = config.load_preregistration(
        write(tmp_path, "p.json", skeleton_prereg()), allow_incomplete=True
    )
    assert pre.approved_on is None
    assert pre.dataset.review_approved is False
    assert pre.ground_truth.method is None
    assert pre.ground_truth.table_version is None
    assert pre.splits.train is None and pre.splits.test is None
    assert pre.bootstrap.seed is None
    assert pre.thresholds.invalid_forecasts_max == 0


def test_require_approval_false_accepts_unapproved_complete_file(tmp_path):
    d = complete_prereg()
    d["approved_on"] = None
    d["dataset"]["review_approved"] = False
    path = write(tmp_path, "p.json", d)
    with pytest.raises(PreregistrationError):
        config.load_preregistration(path)
    pre = config.load_preregistration(path, require_approval=False)
    assert pre.approved_on is None
    assert pre.dataset.review_approved is False


def test_require_approval_false_still_requires_other_fields(tmp_path):
    d = complete_prereg()
    d["approved_on"] = None
    d["bootstrap"]["seed"] = None
    with pytest.raises(PreregistrationError):
        config.load_preregistration(write(tmp_path, "p.json", d), require_approval=False)


def _incomplete_cases():
    def approved_on_missing(d):
        del d["approved_on"]

    def approved_on_null(d):
        d["approved_on"] = None

    def not_reviewed(d):
        d["dataset"]["review_approved"] = False

    def dataset_id_empty(d):
        d["dataset"]["id"] = ""

    def dataset_sha_empty(d):
        d["dataset"]["sha256"] = ""

    def method_unset(d):
        d["ground_truth"]["method"] = None

    def method_placeholder(d):
        d["ground_truth"]["method"] = "published_value|computed"

    def table_version_null(d):
        d["ground_truth"]["table_version"] = None

    def table_version_empty(d):
        d["ground_truth"]["table_version"] = ""

    def train_unset(d):
        d["splits"]["train"] = []

    def validation_null(d):
        d["splits"]["validation"] = None

    def test_unset(d):
        d["splits"]["test"] = []

    def seed_null(d):
        d["bootstrap"]["seed"] = None

    return [
        approved_on_missing, approved_on_null, not_reviewed, dataset_id_empty,
        dataset_sha_empty, method_unset, method_placeholder, table_version_null,
        table_version_empty, train_unset, validation_null, test_unset, seed_null,
    ]


@pytest.mark.parametrize("mutate", _incomplete_cases(), ids=lambda f: f.__name__)
def test_default_mode_rejects_each_incomplete_field(tmp_path, mutate):
    d = complete_prereg()
    mutate(d)
    with pytest.raises(PreregistrationError):
        config.load_preregistration(write(tmp_path, "p.json", d))


def test_null_table_version_rejected_in_default_mode_only(tmp_path):
    d = complete_prereg()
    d["ground_truth"]["table_version"] = None
    path = write(tmp_path, "p.json", d)
    with pytest.raises(PreregistrationError):
        config.load_preregistration(path)
    with pytest.raises(PreregistrationError):
        config.load_preregistration(path, require_approval=False)
    assert config.load_preregistration(path, allow_incomplete=True).ground_truth.table_version is None


def test_unreadable_or_invalid_json_rejected(tmp_path):
    with pytest.raises(PreregistrationError):
        config.load_preregistration(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(PreregistrationError):
        config.load_preregistration(bad)


# ------------------------------------------------------------------ freeze

@pytest.mark.parametrize("key", sorted(config._FREEZE_KEYS - {"schema_version"}))
def test_each_missing_freeze_key_rejected(tmp_path, key):
    d = freeze_dict()
    del d[key]
    with pytest.raises(PreregistrationError):
        config.load_freeze(write(tmp_path, "f.json", d))


def test_freeze_with_self_hash_rejected(tmp_path):
    for key in ("freeze_sha256", "self_sha256", "phase_d/freeze.json"):
        d = freeze_dict()
        d[key] = SHA_A
        with pytest.raises(PreregistrationError):
            config.load_freeze(write(tmp_path, "f.json", d))


def test_freeze_selected_candidate_must_be_registered(tmp_path):
    d = freeze_dict()
    d["selected_candidate"] = "unknown"
    with pytest.raises(PreregistrationError):
        config.load_freeze(write(tmp_path, "f.json", d))


def test_candidate_missing_field_rejected(tmp_path):
    d = candidate_dict()
    d2 = copy.deepcopy(d)
    del d2["alpha_grid"]
    with pytest.raises(PreregistrationError):
        config.load_candidate(write(tmp_path, "c.json", d2))
