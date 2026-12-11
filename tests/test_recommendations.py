"""Tests for app.recommendations.get_recommendations.

Requirements covered: 5.2-5.9, 6.2-6.8, 13.3, 13.4.
"""

import pytest

from app.recommendations import AQI_RECOMMENDATIONS, get_recommendations

# Exact texts that already existed before the change.
GOOD_MSG = "Air quality is good for outdoor activities."
USG_MSG = "Consider reducing prolonged outdoor activity."
UNKNOWN_AQI_MSG = "Air quality information is currently unavailable."
TEMP_UNAVAILABLE = "Temperature information is currently unavailable."
UV_UNAVAILABLE = "UV information is currently unavailable."
HOT_MSG = "Stay hydrated and avoid strenuous outdoor activity during hotter periods."
COLD_MSG = "Consider carrying an extra layer of clothing."
SUN_MSG = "Use sun protection when spending time outdoors."

# A mild temperature and low UV, so only the AQI message varies in tests.
MILD_TEMP = 25
LOW_UV = 3


# ---------------------------------------------------------------- AQI table

def test_table_has_exactly_the_seven_categories():
    assert set(AQI_RECOMMENDATIONS) == {
        "Good",
        "Moderate",
        "Unhealthy for Sensitive Groups",
        "Unhealthy",
        "Very Unhealthy",
        "Hazardous",
        "Unknown",
    }


def test_all_seven_aqi_messages_are_different():
    messages = list(AQI_RECOMMENDATIONS.values())
    assert len(messages) == 7
    assert len(set(messages)) == 7


def test_existing_messages_are_unchanged():
    assert AQI_RECOMMENDATIONS["Good"] == GOOD_MSG
    assert AQI_RECOMMENDATIONS["Unhealthy for Sensitive Groups"] == USG_MSG
    assert AQI_RECOMMENDATIONS["Unknown"] == UNKNOWN_AQI_MSG


# ------------------------------------------------------- AQI boundaries

@pytest.mark.parametrize(
    "aqi, category",
    [
        (0, "Good"),
        (50, "Good"),
        (51, "Moderate"),
        (100, "Moderate"),
        (101, "Unhealthy for Sensitive Groups"),
        (150, "Unhealthy for Sensitive Groups"),
        (151, "Unhealthy"),
        (200, "Unhealthy"),
        (201, "Very Unhealthy"),
        (300, "Very Unhealthy"),
        (301, "Hazardous"),
        (500, "Hazardous"),
    ],
)
def test_aqi_boundaries_give_matching_message(aqi, category):
    result = get_recommendations(aqi, MILD_TEMP, LOW_UV)
    assert AQI_RECOMMENDATIONS[category] in result
    assert result[0] == AQI_RECOMMENDATIONS[category]


def test_moderate_aqi_is_not_ignored():
    result = get_recommendations(75, MILD_TEMP, LOW_UV)
    assert AQI_RECOMMENDATIONS["Moderate"] in result


def test_good_and_usg_use_existing_text():
    assert get_recommendations(10, MILD_TEMP, LOW_UV)[0] == GOOD_MSG
    assert get_recommendations(120, MILD_TEMP, LOW_UV)[0] == USG_MSG


@pytest.mark.parametrize(
    "bad_aqi",
    [None, -1, 501, float("nan"), float("inf"), "abc", True, []],
)
def test_invalid_aqi_gives_unknown_message(bad_aqi):
    result = get_recommendations(bad_aqi, MILD_TEMP, LOW_UV)
    assert result[0] == UNKNOWN_AQI_MSG


def test_aqi_message_is_always_first():
    result = get_recommendations(400, 40, 9)
    assert result[0] == AQI_RECOMMENDATIONS["Hazardous"]


# ------------------------------------------------------------ temperature

@pytest.mark.parametrize(
    "temperature, expected_message",
    [
        (14.9, COLD_MSG),
        (15, COLD_MSG),
        (15.1, None),
        (34.9, None),
        (35, HOT_MSG),
        (35.1, HOT_MSG),
    ],
)
def test_temperature_thresholds(temperature, expected_message):
    result = get_recommendations(25, temperature, LOW_UV)
    if expected_message is None:
        assert COLD_MSG not in result
        assert HOT_MSG not in result
        assert TEMP_UNAVAILABLE not in result
    else:
        assert expected_message in result


@pytest.mark.parametrize(
    "bad_temperature", [None, -91, 61, float("nan"), "abc", True]
)
def test_invalid_temperature_is_unavailable(bad_temperature):
    result = get_recommendations(25, bad_temperature, LOW_UV)
    assert TEMP_UNAVAILABLE in result
    assert COLD_MSG not in result
    assert HOT_MSG not in result


# ------------------------------------------------------------------- UV

@pytest.mark.parametrize(
    "uv, expects_sun_message",
    [(5.9, False), (6, True), (6.1, True)],
)
def test_uv_threshold(uv, expects_sun_message):
    result = get_recommendations(25, MILD_TEMP, uv)
    assert (SUN_MSG in result) is expects_sun_message
    assert UV_UNAVAILABLE not in result


@pytest.mark.parametrize("bad_uv", [None, -1, 21, float("inf"), "abc", False])
def test_invalid_uv_is_unavailable(bad_uv):
    result = get_recommendations(25, MILD_TEMP, bad_uv)
    assert UV_UNAVAILABLE in result
    assert SUN_MSG not in result


# --------------------------------------------------- None / odd types

def test_all_none_inputs():
    result = get_recommendations(None, None, None)
    assert result == [UNKNOWN_AQI_MSG, TEMP_UNAVAILABLE, UV_UNAVAILABLE]


@pytest.mark.parametrize("odd", [[], [1, 2], {}, {"a": 1}, object()])
def test_unexpected_types_do_not_raise(odd):
    result = get_recommendations(odd, odd, odd)
    assert result == [UNKNOWN_AQI_MSG, TEMP_UNAVAILABLE, UV_UNAVAILABLE]


@pytest.mark.parametrize(
    "aqi, temperature, uv",
    [
        (None, None, None),
        (0, 15, 0),
        (500, 35, 20),
        (-5, 100, -3),
        ("x", [], {}),
        (60, 20, 2),
    ],
)
def test_result_is_non_empty_list_of_strings(aqi, temperature, uv):
    result = get_recommendations(aqi, temperature, uv)
    assert isinstance(result, list)
    assert len(result) > 0
    assert all(isinstance(message, str) for message in result)


# ------------------------------------------------------------- ordering

def test_combined_messages_are_in_order_aqi_temperature_uv():
    result = get_recommendations(250, 38, 9)
    assert result == [AQI_RECOMMENDATIONS["Very Unhealthy"], HOT_MSG, SUN_MSG]
