
from app.data_processor import normalize_environment_data


def test_normalization():

    air_quality_data = {
        "hourly": {
            "time": ["2026-12-11T00:00", "2026-12-11T01:00"],
            "us_aqi": [50, 120],
            "pm2_5": [10, 30]
        }
    }

    weather_data = {
        "hourly": {
            "time": ["2026-12-11T00:00", "2026-12-11T01:00"],
            "temperature_2m": [25, 30],
            "uv_index": [3, 5]
        }
    }

    result = normalize_environment_data(
        air_quality_data,
        weather_data
    )

    assert len(result) == 2

    assert result[0]["time"] == "2026-12-11T00:00"
    assert result[0]["us_aqi"] == 50
    assert result[0]["temperature_2m"] == 25

    assert result[1]["us_aqi"] == 120
    assert result[1]["temperature_2m"] == 30


def test_missing_values():

    air_quality_data = {
        "hourly": {
            "time": ["2026-12-11T00:00"],
            "us_aqi": [None],
            "pm2_5": [None]
        }
    }

    weather_data = {
        "hourly": {
            "time": ["2026-12-11T00:00"],
            "temperature_2m": [None],
            "uv_index": [None]
        }
    }

    result = normalize_environment_data(
        air_quality_data,
        weather_data
    )

    assert len(result) == 1
    assert result[0]["us_aqi"] is None
    assert result[0]["temperature_2m"] is None
    assert result[0]["uv_index"] is None



# ---------------------------------------------------------------------------
# Tests added for the pipeline-hardening spec (Requirements 8, 9, 10)
# ---------------------------------------------------------------------------

from pathlib import Path

import pytest

import app.data_processor as data_processor_module
from app.constants import AIR_QUALITY_FIELDS, WEATHER_FIELDS

EXPECTED_KEYS = ["time"] + AIR_QUALITY_FIELDS + WEATHER_FIELDS
T0 = "2026-12-11T00:00"
T1 = "2026-12-11T01:00"
T2 = "2026-12-11T02:00"


def air(times, **fields):
    """Build an air-quality response with the given times and fields."""
    return {"hourly": {"time": times, **fields}}


def weather(times, **fields):
    """Build a weather response (same shape as air)."""
    return {"hourly": {"time": times, **fields}}


# --- Requirement 9: record schema -----------------------------------------

def test_every_record_has_time_and_all_13_fields():
    result = normalize_environment_data(
        air([T0, T1], us_aqi=[1, 2]),
        weather([T0, T1], temperature_2m=[3, 4]),
    )
    assert len(EXPECTED_KEYS) == 14
    for record in result:
        assert set(record.keys()) == set(EXPECTED_KEYS)


def test_timestamp_only_in_air_source_gives_none_weather_fields():
    result = normalize_environment_data(
        air([T0], us_aqi=[40]),
        weather([T1], temperature_2m=[20]),
    )
    by_time = {r["time"]: r for r in result}
    assert by_time[T0]["us_aqi"] == 40
    for field in WEATHER_FIELDS:
        assert by_time[T0][field] is None


def test_timestamp_only_in_weather_source_gives_none_air_fields():
    result = normalize_environment_data(
        air([T0], us_aqi=[40]),
        weather([T1], temperature_2m=[20]),
    )
    by_time = {r["time"]: r for r in result}
    assert by_time[T1]["temperature_2m"] == 20
    for field in AIR_QUALITY_FIELDS:
        assert by_time[T1][field] is None


def test_field_missing_from_source_is_none_in_every_record():
    result = normalize_environment_data(
        air([T0, T1], us_aqi=[1, 2]),
        weather([T0, T1], temperature_2m=[3, 4]),
    )
    for record in result:
        assert record["pm10"] is None
        assert record["weather_code"] is None


def test_short_value_list_gives_none_for_missing_positions():
    result = normalize_environment_data(
        air([T0, T1, T2], us_aqi=[10]),
        None,
    )
    assert [r["us_aqi"] for r in result] == [10, None, None]


def test_non_list_field_value_gives_none():
    result = normalize_environment_data(
        air([T0, T1], us_aqi="oops", pm10=5, pm2_5=[7, 8]),
        None,
    )
    assert [r["us_aqi"] for r in result] == [None, None]
    assert [r["pm10"] for r in result] == [None, None]
    assert [r["pm2_5"] for r in result] == [7, 8]


def test_records_are_sorted_by_time_ascending():
    result = normalize_environment_data(
        air([T2, T0], us_aqi=[3, 1]),
        weather([T1], temperature_2m=[2]),
    )
    assert [r["time"] for r in result] == [T0, T1, T2]
    assert [r["us_aqi"] for r in result] == [1, None, 3]


def test_source_values_are_kept_unchanged():
    values = [0, 12.5, "text", None, -3]
    times = [T0, T1, T2, "2026-12-11T03:00", "2026-12-11T04:00"]
    result = normalize_environment_data(air(times, us_aqi=values), None)
    assert [r["us_aqi"] for r in result] == values


# --- Requirement 10: None / empty / bad input -----------------------------

BAD_SOURCES = [
    None,
    {},
    [],
    "not a dict",
    42,
    {"hourly": None},
    {"hourly": "text"},
    {"hourly": [1, 2]},
    {"hourly": {}},
    {"hourly": {"time": None}},
    {"hourly": {"time": "2026-12-11T00:00"}},
    {"hourly": {"us_aqi": [1]}},
]


@pytest.mark.parametrize("bad", BAD_SOURCES)
def test_bad_air_argument_is_treated_as_no_data(bad):
    result = normalize_environment_data(
        bad, weather([T0], temperature_2m=[20])
    )
    assert len(result) == 1
    assert result[0]["temperature_2m"] == 20
    assert result[0]["us_aqi"] is None


@pytest.mark.parametrize("bad", BAD_SOURCES)
def test_bad_weather_argument_is_treated_as_no_data(bad):
    result = normalize_environment_data(
        air([T0], us_aqi=[40]), bad
    )
    assert len(result) == 1
    assert result[0]["us_aqi"] == 40
    assert result[0]["temperature_2m"] is None


@pytest.mark.parametrize("bad", BAD_SOURCES)
def test_both_arguments_bad_returns_empty_list(bad):
    assert normalize_environment_data(bad, bad) == []


def test_none_timestamp_entries_are_skipped():
    result = normalize_environment_data(
        air([T0, None, T1], us_aqi=[1, 2, 3]),
        None,
    )
    assert [r["time"] for r in result] == [T0, T1]
    # Values stay matched to their original positions.
    assert [r["us_aqi"] for r in result] == [1, 3]


def test_both_sources_empty_returns_empty_list():
    assert normalize_environment_data({}, {}) == []
    assert normalize_environment_data(None, None) == []


# --- Requirement 8: schema follows the constants --------------------------

def test_all_fields_equals_constants():
    assert data_processor_module.ALL_FIELDS == (
        AIR_QUALITY_FIELDS + WEATHER_FIELDS
    )


def test_data_processor_has_no_hard_coded_field_names():
    source = Path(data_processor_module.__file__).read_text(encoding="utf-8")
    for field in AIR_QUALITY_FIELDS + WEATHER_FIELDS:
        assert field not in source
