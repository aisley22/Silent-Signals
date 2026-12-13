"""Tests for phase_d.dataset: loading, hourly grid, quality summary, manifest.

Offline only. Every file is written under pytest tmp_path.
"""

import hashlib
import json

import numpy as np
import pytest

from phase_d.dataset import (
    MANIFEST_PATH,
    HourlySeries,
    check_manifest,
    load_observations,
    quality_summary,
)
from phase_d.errors import DatasetError
from phase_d.phase_d_support import build_csv

HEADER = "location_id,time,us_aqi,pm2_5\n"


def _write(tmp_path, text, name="obs.csv"):
    path = tmp_path / name
    data = text.encode("utf-8") if isinstance(text, str) else text
    path.write_bytes(data)
    return path, hashlib.sha256(data).hexdigest()


def _load(tmp_path, text):
    path, digest = _write(tmp_path, text)
    return load_observations(path, digest)


# ---------------------------------------------------------------- hash first


def test_hash_checked_before_parsing(tmp_path):
    path, _ = _write(tmp_path, b"\xff\xfe\x00 not a csv \x00\x01")
    with pytest.raises(DatasetError, match="hash mismatch"):
        load_observations(path, "0" * 64)


def test_hash_mismatch_on_valid_file(tmp_path):
    path, _ = _write(tmp_path, build_csv(n_locations=1, n_hours=4))
    with pytest.raises(DatasetError, match="hash mismatch"):
        load_observations(path, "0" * 64)


def test_hash_match_loads(tmp_path):
    series = _load(tmp_path, build_csv(n_locations=2, n_hours=5))
    assert set(series) == {"loc_0", "loc_1"}
    assert series["loc_0"].times.shape == (5,)


# -------------------------------------------------------------- error cases


def test_missing_file_names_the_file(tmp_path):
    with pytest.raises(DatasetError, match="no_such_file.csv"):
        load_observations(tmp_path / "no_such_file.csv", "0" * 64)


def test_duplicate_timestamp_names_location_and_time(tmp_path):
    text = (
        HEADER
        + "loc_x,2024-01-01T00:00:00Z,1,2\n"
        + "loc_x,2024-01-01T00:00:00Z,1,2\n"
    )
    with pytest.raises(DatasetError) as info:
        _load(tmp_path, text)
    assert "loc_x" in str(info.value)
    assert "2024-01-01T00" in str(info.value)
    assert "duplicate" in str(info.value)


def test_unsorted_timestamps(tmp_path):
    text = (
        HEADER
        + "loc_x,2024-01-01T02:00:00Z,1,2\n"
        + "loc_x,2024-01-01T01:00:00Z,1,2\n"
    )
    with pytest.raises(DatasetError) as info:
        _load(tmp_path, text)
    assert "unsorted" in str(info.value)
    assert "loc_x" in str(info.value)


def test_non_hourly_step(tmp_path):
    text = (
        HEADER
        + "loc_x,2024-01-01T00:00:00Z,1,2\n"
        + "loc_x,2024-01-01T00:30:00Z,1,2\n"
    )
    with pytest.raises(DatasetError, match="non-hourly"):
        _load(tmp_path, text)


def test_missing_required_column(tmp_path):
    text = "location_id,us_aqi\nloc_x,1\n"
    with pytest.raises(DatasetError, match="time"):
        _load(tmp_path, text)


def test_non_numeric_value(tmp_path):
    text = HEADER + "loc_x,2024-01-01T00:00:00Z,abc,2\n"
    with pytest.raises(DatasetError) as info:
        _load(tmp_path, text)
    assert "non-numeric" in str(info.value)
    assert "loc_x" in str(info.value)


# ------------------------------------------------------------ hourly grid


def test_gaps_become_nan_rows_on_regular_grid(tmp_path):
    text = (
        HEADER
        + "loc_x,2024-01-01T00:00:00Z,10,1\n"
        + "loc_x,2024-01-01T01:00:00Z,20,2\n"
        + "loc_x,2024-01-01T04:00:00Z,50,5\n"
    )
    item = _load(tmp_path, text)["loc_x"]
    assert item.times.shape == (5,)
    steps = np.diff(item.times)
    assert np.all(steps == np.timedelta64(1, "h"))
    aqi = item.values["us_aqi"]
    assert aqi[0] == 10 and aqi[1] == 20 and aqi[4] == 50
    assert np.isnan(aqi[2]) and np.isnan(aqi[3])


def test_locations_are_independent_grids(tmp_path):
    text = (
        HEADER
        + "a,2024-01-01T00:00:00Z,1,1\n"
        + "a,2024-01-01T01:00:00Z,2,1\n"
        + "b,2024-01-02T00:00:00Z,3,1\n"
    )
    series = _load(tmp_path, text)
    assert series["a"].times.shape == (2,)
    assert series["b"].times.shape == (1,)


# --------------------------------------------------------- quality_summary


def test_quality_summary_exact_values(tmp_path):
    # Hours 0..5; hours 2 and 3 absent (one gap of two hours).
    # us_aqi NaN at 1, 2, 3 (3/6); pm2_5 NaN at 2, 3 (2/6).
    text = (
        HEADER
        + "loc_x,2024-01-01T00:00:00Z,1,2\n"
        + "loc_x,2024-01-01T01:00:00Z,,2\n"
        + "loc_x,2024-01-01T04:00:00Z,5,6\n"
        + "loc_x,2024-01-01T05:00:00Z,6,7\n"
    )
    summary = quality_summary(_load(tmp_path, text))
    assert set(summary) == {"loc_x"}
    info = summary["loc_x"]
    assert info["rows"] == 6
    assert info["missing_rate"]["us_aqi"] == pytest.approx(3 / 6)
    assert info["missing_rate"]["pm2_5"] == pytest.approx(2 / 6)
    assert info["duplicate_timestamps"] == 0
    assert info["gaps"] == 1


def test_quality_summary_counts_duplicates_and_two_gaps():
    nan = np.nan
    times = np.array(
        ["2024-01-01T00", "2024-01-01T01", "2024-01-01T01", "2024-01-01T02",
         "2024-01-01T03"],
        dtype="datetime64[h]",
    )
    item = HourlySeries(
        location_id="d",
        times=times,
        values={"us_aqi": np.array([nan, 1.0, 2.0, nan, 3.0])},
    )
    info = quality_summary({"d": item})["d"]
    assert info["rows"] == 5
    assert info["duplicate_timestamps"] == 1
    assert info["gaps"] == 2
    assert info["missing_rate"]["us_aqi"] == pytest.approx(2 / 5)


def test_quality_summary_reports_only_quality_facts(tmp_path):
    summary = quality_summary(_load(tmp_path, build_csv(n_locations=2, n_hours=6)))
    for info in summary.values():
        assert set(info) == {"rows", "missing_rate", "duplicate_timestamps", "gaps"}
        assert set(info["missing_rate"]) <= {
            "us_aqi", "pm2_5", "pm10", "nitrogen_dioxide", "ozone",
            "sulphur_dioxide", "carbon_monoxide", "temperature_2m",
            "relative_humidity_2m", "wind_speed_10m", "precipitation",
        }
    flat = json.dumps(summary).lower()
    for word in ("forecast", "error", "mae", "rmse", "prediction"):
        assert word not in flat


# -------------------------------------------------------------- manifest


def _manifest():
    return {
        "dataset_id": "ds-1",
        "source": "example provider",
        "retrieval_date": "2024-06-01",
        "row_counts": {"loc_0": 100, "loc_1": 100},
        "sha256": "a" * 64,
    }


def test_default_manifest_path_constant():
    assert MANIFEST_PATH.as_posix() == "data/manifest.json"
    assert str(MANIFEST_PATH).replace("\\", "/") == "data/manifest.json"


def test_manifest_accepts_valid_dict_and_file(tmp_path):
    assert check_manifest(_manifest())["dataset_id"] == "ds-1"
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(_manifest()), encoding="utf-8")
    assert check_manifest(path)["sha256"] == "a" * 64


@pytest.mark.parametrize(
    "key", ["dataset_id", "source", "retrieval_date", "row_counts", "sha256"]
)
def test_manifest_rejects_missing_key(key):
    bad = _manifest()
    del bad[key]
    with pytest.raises(DatasetError, match=key):
        check_manifest(bad)


def test_manifest_rejects_data_rows():
    bad = _manifest()
    bad["rows"] = [{"time": "2024-01-01T00:00:00Z", "us_aqi": 1.0}]
    with pytest.raises(DatasetError, match="data rows"):
        check_manifest(bad)


def test_manifest_rejects_missing_file(tmp_path):
    with pytest.raises(DatasetError, match="nope.json"):
        check_manifest(tmp_path / "nope.json")
