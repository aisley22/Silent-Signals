"""Tests for app/config.py."""

import dataclasses
import os
from pathlib import Path

import pytest

from app import config, data_fetcher
from app.config import get_settings
from app.errors import ConfigurationError

AIR_URL = "SILENT_SIGNALS_AIR_QUALITY_URL"
WEATHER_URL = "SILENT_SIGNALS_WEATHER_URL"
TIMEOUT = "SILENT_SIGNALS_TIMEOUT_SECONDS"
DAYS = "SILENT_SIGNALS_FORECAST_DAYS"


def test_defaults_match_old_values():
    s = get_settings()
    assert s.air_quality_url == "https://air-quality-api.open-meteo.com/v1/air-quality"
    assert s.weather_url == "https://api.open-meteo.com/v1/forecast"
    assert s.timeout_seconds == 20
    assert s.forecast_days == 1
    assert data_fetcher.AIR_QUALITY_URL == config.DEFAULT_AIR_QUALITY_URL
    assert data_fetcher.WEATHER_URL == config.DEFAULT_WEATHER_URL


def test_each_override_works(monkeypatch):
    monkeypatch.setenv(AIR_URL, "http://localhost:1/air")
    monkeypatch.setenv(WEATHER_URL, "https://example.com/w")
    monkeypatch.setenv(TIMEOUT, "5.5")
    monkeypatch.setenv(DAYS, "3")
    s = get_settings()
    assert s.air_quality_url == "http://localhost:1/air"
    assert s.weather_url == "https://example.com/w"
    assert s.timeout_seconds == 5.5
    assert s.forecast_days == 3


@pytest.mark.parametrize("name", [AIR_URL, WEATHER_URL, TIMEOUT, DAYS])
@pytest.mark.parametrize("value", ["", "   "])
def test_empty_means_default(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    assert get_settings() == config.Settings()


@pytest.mark.parametrize(
    "name, value",
    [
        (TIMEOUT, "0"),
        (TIMEOUT, "-1"),
        (TIMEOUT, "nan"),
        (TIMEOUT, "inf"),
        (TIMEOUT, "abc"),
        (DAYS, "0"),
        (DAYS, "8"),
        (DAYS, "2.5"),
        (DAYS, "x"),
        (AIR_URL, "ftp://x"),
        (AIR_URL, "example.com"),
        (WEATHER_URL, "ftp://x"),
        (WEATHER_URL, "example.com"),
    ],
)
def test_invalid_values_raise_with_name_and_value(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError) as info:
        get_settings()
    assert name in str(info.value)
    assert repr(value) in str(info.value)


def test_timeout_message_wording(monkeypatch):
    monkeypatch.setenv(TIMEOUT, "abc")
    with pytest.raises(ConfigurationError, match="must be a number greater than 0, got 'abc'"):
        get_settings()


@pytest.mark.parametrize("value", ["1", "7"])
def test_forecast_days_boundaries(monkeypatch, value):
    monkeypatch.setenv(DAYS, value)
    assert get_settings().forecast_days == int(value)


def test_small_timeout_is_valid(monkeypatch):
    monkeypatch.setenv(TIMEOUT, "0.5")
    assert get_settings().timeout_seconds == 0.5


def test_settings_are_read_on_every_call(monkeypatch):
    monkeypatch.setenv(DAYS, "2")
    assert get_settings().forecast_days == 2
    monkeypatch.setenv(DAYS, "4")
    assert get_settings().forecast_days == 4
    monkeypatch.delenv(DAYS)
    assert get_settings().forecast_days == 1


def test_settings_is_frozen():
    s = get_settings()
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.forecast_days = 5


def test_config_source_has_no_forbidden_imports():
    source = Path(config.__file__).read_text(encoding="utf-8").lower()
    assert "fastapi" not in source
    assert "dotenv" not in source


def test_isolation_sets_variable_inside_test(monkeypatch):
    # The autouse fixture removed the variables before this test started.
    assert DAYS not in os.environ
    monkeypatch.setenv(DAYS, "5")
    assert get_settings().forecast_days == 5


def test_isolation_variable_does_not_leak():
    # Runs after the previous test; the value set there must be gone.
    assert DAYS not in os.environ
