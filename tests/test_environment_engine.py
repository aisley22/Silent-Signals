"""Tests for app.environment_engine.analyze_environment."""

import pytest

from app.environment_engine import analyze_environment
from app.recommendations import AQI_RECOMMENDATIONS

EXPECTED_KEYS = {
    "time",
    "aqi",
    "aqi_category",
    "temperature",
    "uv_index",
    "recommendations",
}

TEMP_UNAVAILABLE = "Temperature information is currently unavailable."
UV_UNAVAILABLE = "UV information is currently unavailable."


def test_full_record_returns_expected_result():
    record = {
        "time": "2024-01-01T12:00",
        "us_aqi": 50,
        "temperature_2m": 20,
        "uv_index": 3,
    }
    result = analyze_environment(record)

    assert set(result.keys()) == EXPECTED_KEYS
    assert result["time"] == "2024-01-01T12:00"
    assert result["aqi"] == 50.0
    assert result["aqi_category"] == "Good"
    assert result["temperature"] == 20.0
    assert result["uv_index"] == 3.0
    assert result["recommendations"] == [AQI_RECOMMENDATIONS["Good"]]


def test_missing_temperature_and_uv_give_none_and_messages():
    result = analyze_environment({"time": "t", "us_aqi": 50})

    assert result["temperature"] is None
    assert result["uv_index"] is None
    assert TEMP_UNAVAILABLE in result["recommendations"]
    assert UV_UNAVAILABLE in result["recommendations"]


def test_none_values_give_none_and_messages():
    record = {
        "time": "t",
        "us_aqi": 50,
        "temperature_2m": None,
        "uv_index": None,
    }
    result = analyze_environment(record)

    assert result["temperature"] is None
    assert result["uv_index"] is None
    assert TEMP_UNAVAILABLE in result["recommendations"]
    assert UV_UNAVAILABLE in result["recommendations"]


@pytest.mark.parametrize("bad_record", [None, [], "text", 42])
def test_non_dict_record_is_treated_as_empty(bad_record):
    result = analyze_environment(bad_record)

    assert set(result.keys()) == EXPECTED_KEYS
    assert result["time"] is None
    assert result["aqi"] is None
    assert result["aqi_category"] == "Unknown"


def test_missing_time_gives_none():
    result = analyze_environment({"us_aqi": 50})
    assert result["time"] is None


@pytest.mark.parametrize("bad_aqi", [600, "abc", float("nan"), True])
def test_invalid_aqi_gives_none_and_unknown(bad_aqi):
    result = analyze_environment({"us_aqi": bad_aqi})

    assert result["aqi"] is None
    assert result["aqi_category"] == "Unknown"
    assert result["recommendations"][0] == AQI_RECOMMENDATIONS["Unknown"]


def test_invalid_temperature_gives_none():
    result = analyze_environment({"us_aqi": 50, "temperature_2m": 100})

    assert result["temperature"] is None
    assert TEMP_UNAVAILABLE in result["recommendations"]


def test_invalid_uv_gives_none():
    result = analyze_environment({"us_aqi": 50, "uv_index": -1})

    assert result["uv_index"] is None
    assert UV_UNAVAILABLE in result["recommendations"]


def test_numeric_string_is_accepted():
    result = analyze_environment({"us_aqi": "75"})

    assert result["aqi"] == 75.0
    assert result["aqi_category"] == "Moderate"


@pytest.mark.parametrize(
    "aqi", [0, 50, 51, 100, 101, 150, 151, 200, 201, 300, 301, 500]
)
def test_first_recommendation_matches_category(aqi):
    result = analyze_environment({"us_aqi": aqi})

    expected = AQI_RECOMMENDATIONS[result["aqi_category"]]
    assert result["recommendations"][0] == expected


def test_extra_keys_are_ignored():
    record = {"us_aqi": 50, "pm10": 12, "city": "Oslo"}
    result = analyze_environment(record)

    assert set(result.keys()) == EXPECTED_KEYS
