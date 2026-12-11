
import pytest

from app.classifier import classify_aqi


def test_good_aqi():
    assert classify_aqi(35) == "Good"
    assert classify_aqi(50) == "Good"


def test_moderate_aqi():
    assert classify_aqi(51) == "Moderate"
    assert classify_aqi(100) == "Moderate"


def test_unhealthy_for_sensitive_groups():
    assert classify_aqi(101) == "Unhealthy for Sensitive Groups"
    assert classify_aqi(150) == "Unhealthy for Sensitive Groups"


def test_unhealthy_aqi():
    assert classify_aqi(151) == "Unhealthy"
    assert classify_aqi(200) == "Unhealthy"


def test_very_unhealthy_aqi():
    assert classify_aqi(201) == "Very Unhealthy"
    assert classify_aqi(300) == "Very Unhealthy"


def test_hazardous_aqi():
    assert classify_aqi(301) == "Hazardous"
    assert classify_aqi(500) == "Hazardous"


def test_invalid_aqi():
    assert classify_aqi(-5) == "Unknown"
    assert classify_aqi(501) == "Unknown"
    assert classify_aqi(None) == "Unknown"
    assert classify_aqi("invalid") == "Unknown"


def test_nan_and_infinite_aqi():
    assert classify_aqi(float("nan")) == "Unknown"
    assert classify_aqi(float("inf")) == "Unknown"
    assert classify_aqi(float("-inf")) == "Unknown"


def test_bool_aqi_is_unknown():
    assert classify_aqi(True) == "Unknown"
    assert classify_aqi(False) == "Unknown"


def test_numeric_string_aqi():
    assert classify_aqi("35") == "Good"
    assert classify_aqi("50") == "Good"
    assert classify_aqi("51") == "Moderate"
    assert classify_aqi("500") == "Hazardous"
    assert classify_aqi(" 120 ") == "Unhealthy for Sensitive Groups"


def test_non_numeric_string_aqi():
    assert classify_aqi("abc") == "Unknown"
    assert classify_aqi("") == "Unknown"


def test_fractional_boundaries():
    assert classify_aqi(50.5) == "Moderate"
    assert classify_aqi(100.5) == "Unhealthy for Sensitive Groups"
    assert classify_aqi(300.5) == "Hazardous"


def test_range_edges():
    assert classify_aqi(0) == "Good"
    assert classify_aqi(500) == "Hazardous"
    assert classify_aqi(500.01) == "Unknown"
    assert classify_aqi(-0.01) == "Unknown"


def test_unexpected_types():
    assert classify_aqi([]) == "Unknown"
    assert classify_aqi([35]) == "Unknown"
    assert classify_aqi({}) == "Unknown"
    assert classify_aqi({"aqi": 35}) == "Unknown"
