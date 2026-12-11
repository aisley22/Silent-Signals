"""Tests for app/validation.py."""

import pytest

from app.errors import InvalidCoordinatesError
from app.validation import (
    AQI_RANGE,
    TEMPERATURE_RANGE,
    UV_RANGE,
    validate_aqi,
    validate_coordinates,
    validate_temperature,
    validate_uv,
)

# (validator, low limit, high limit, a value in the middle)
READING_CASES = [
    (validate_aqi, 0, 500, 42),
    (validate_temperature, -90, 60, 21.5),
    (validate_uv, 0, 20, 7),
]
VALIDATORS = [case[0] for case in READING_CASES]


def test_range_constants():
    assert AQI_RANGE == (0, 500)
    assert TEMPERATURE_RANGE == (-90, 60)
    assert UV_RANGE == (0, 20)


@pytest.mark.parametrize("validator, low, high, middle", READING_CASES)
def test_valid_values_returned_as_float(validator, low, high, middle):
    result = validator(middle)
    assert result == middle
    assert isinstance(result, float)


@pytest.mark.parametrize("validator, low, high, middle", READING_CASES)
def test_limits_are_accepted(validator, low, high, middle):
    assert validator(low) == low
    assert validator(high) == high
    assert isinstance(validator(low), float)


@pytest.mark.parametrize("validator, low, high, middle", READING_CASES)
def test_just_outside_limits_rejected(validator, low, high, middle):
    assert validator(low - 0.001) is None
    assert validator(high + 0.001) is None
    assert validator(low - 1) is None
    assert validator(high + 1) is None


@pytest.mark.parametrize("validator", VALIDATORS)
def test_none_gives_none(validator):
    assert validator(None) is None


@pytest.mark.parametrize("validator", VALIDATORS)
@pytest.mark.parametrize("flag", [True, False])
def test_bool_rejected(validator, flag):
    assert validator(flag) is None


@pytest.mark.parametrize("validator", VALIDATORS)
@pytest.mark.parametrize("text, expected", [("10", 10.0), (" 10 ", 10.0), ("10.5", 10.5)])
def test_numeric_strings_converted(validator, text, expected):
    result = validator(text)
    assert result == expected
    assert isinstance(result, float)


@pytest.mark.parametrize("validator", VALIDATORS)
@pytest.mark.parametrize("text", ["abc", "", "   ", "12abc", "1,5"])
def test_bad_strings_rejected(validator, text):
    assert validator(text) is None


@pytest.mark.parametrize("validator", VALIDATORS)
@pytest.mark.parametrize(
    "value", [float("nan"), float("inf"), float("-inf"), "nan", "inf", "-inf"]
)
def test_nan_and_infinity_rejected(validator, value):
    assert validator(value) is None


@pytest.mark.parametrize("validator", VALIDATORS)
@pytest.mark.parametrize("value", [[], [5], {}, {"a": 1}, (1,), object()])
def test_unexpected_types_rejected(validator, value):
    assert validator(value) is None


@pytest.mark.parametrize("validator", VALIDATORS)
def test_out_of_range_string_rejected(validator):
    assert validator("100000") is None


# ---------- validate_coordinates ----------


def test_valid_coordinates():
    lat, lon = validate_coordinates(48.85, 2.35)
    assert (lat, lon) == (48.85, 2.35)
    assert isinstance(lat, float) and isinstance(lon, float)


@pytest.mark.parametrize(
    "lat, lon", [(-90, 0), (90, 0), (0, -180), (0, 180), (90, 180), (-90, -180)]
)
def test_coordinate_limits_accepted(lat, lon):
    assert validate_coordinates(lat, lon) == (float(lat), float(lon))


def test_integers_converted_to_float():
    lat, lon = validate_coordinates(10, 20)
    assert isinstance(lat, float) and isinstance(lon, float)


def test_numeric_string_coordinates():
    assert validate_coordinates("40.5", " -74.0 ") == (40.5, -74.0)


@pytest.mark.parametrize(
    "lat, lon",
    [(90.001, 0), (-90.001, 0), (0, 180.001), (0, -180.001), (91, 0), (0, 181)],
)
def test_just_outside_limits_raise(lat, lon):
    with pytest.raises(InvalidCoordinatesError):
        validate_coordinates(lat, lon)


BAD_VALUES = [None, True, False, "abc", "", float("nan"), float("inf"), float("-inf")]


@pytest.mark.parametrize("bad", BAD_VALUES)
def test_bad_latitude_raises(bad):
    with pytest.raises(InvalidCoordinatesError):
        validate_coordinates(bad, 0)


@pytest.mark.parametrize("bad", BAD_VALUES)
def test_bad_longitude_raises(bad):
    with pytest.raises(InvalidCoordinatesError):
        validate_coordinates(0, bad)


def test_latitude_error_message_has_value_and_range():
    with pytest.raises(InvalidCoordinatesError) as info:
        validate_coordinates(95, 0)
    message = str(info.value)
    assert "95" in message
    assert "-90" in message and "90" in message
    assert "latitude" in message


def test_longitude_error_message_has_value_and_range():
    with pytest.raises(InvalidCoordinatesError) as info:
        validate_coordinates(0, "abc")
    message = str(info.value)
    assert "abc" in message
    assert "-180" in message and "180" in message
    assert "longitude" in message


def test_coordinate_error_is_value_error():
    with pytest.raises(ValueError):
        validate_coordinates(None, None)
