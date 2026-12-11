"""Tests for app/pipeline.py. The fetch functions are replaced by fakes,
so no real network call is made."""

from datetime import datetime, timezone

import pytest

from app import data_fetcher
from app.errors import (
    AllSourcesUnavailableError,
    FetchHTTPError,
    FetchTimeoutError,
    InvalidCoordinatesError,
)
from app.pipeline import get_environment_report

NOW = datetime(2026, 12, 11, 10, 30, tzinfo=timezone.utc)
TIMES = ["2026-12-11T04:00", "2026-12-11T05:00", "2026-12-11T11:00"]


def air_payload(offset=3600, times=TIMES):
    payload = {
        "hourly": {
            "time": list(times),
            "us_aqi": [10, 60, 160][: len(times)],
        }
    }
    if offset is not None:
        payload["utc_offset_seconds"] = offset
    return payload


def weather_payload(offset=3600, times=TIMES):
    payload = {
        "hourly": {
            "time": list(times),
            "temperature_2m": [20, 36, 10][: len(times)],
            "uv_index": [1, 2, 7][: len(times)],
        }
    }
    if offset is not None:
        payload["utc_offset_seconds"] = offset
    return payload


def install(monkeypatch, air=None, weather=None):
    """Replace the fetchers. A value that is an Exception gets raised.
    Returns a list that records each call."""
    calls = []

    def make(name, result):
        def fake(lat, lon):
            calls.append(name)
            if isinstance(result, BaseException):
                raise result
            return result

        return fake

    monkeypatch.setattr(data_fetcher, "fetch_air_quality", make("air", air))
    monkeypatch.setattr(data_fetcher, "fetch_weather", make("weather", weather))
    return calls


def test_success_report_shape(monkeypatch):
    install(monkeypatch, air_payload(), weather_payload())
    report = get_environment_report(10, 20, now=NOW)

    assert set(report) == {"latitude", "longitude", "current", "hourly", "warnings"}
    assert report["warnings"] == []
    assert [h["time"] for h in report["hourly"]] == TIMES
    assert report["hourly"][0]["aqi"] == 10.0
    assert report["hourly"][0]["aqi_category"] == "Good"
    assert report["hourly"][1]["temperature"] == 36.0
    assert report["hourly"][2]["aqi_category"] == "Unhealthy"
    assert report["hourly"][2]["recommendations"]


def test_coordinates_are_validated_floats(monkeypatch):
    install(monkeypatch, air_payload(), weather_payload())
    report = get_environment_report("10", 20, now=NOW)
    assert report["latitude"] == 10.0 and isinstance(report["latitude"], float)
    assert report["longitude"] == 20.0 and isinstance(report["longitude"], float)


def test_invalid_coordinates_call_no_fetch(monkeypatch):
    calls = install(monkeypatch, air_payload(), weather_payload())
    with pytest.raises(InvalidCoordinatesError):
        get_environment_report(100, 20, now=NOW)
    assert calls == []


def test_air_quality_failure_still_builds_report(monkeypatch):
    install(monkeypatch, FetchTimeoutError("slow"), weather_payload())
    report = get_environment_report(10, 20, now=NOW)

    assert len(report["warnings"]) == 1
    assert "air_quality" in report["warnings"][0]
    assert "FetchTimeoutError" in report["warnings"][0]
    first = report["hourly"][0]
    assert first["aqi"] is None
    assert first["aqi_category"] == "Unknown"
    assert first["temperature"] == 20.0
    # Offset comes from the surviving weather source (3600).
    assert report["current"] is report["hourly"][2]
    assert report["current"]["time"] == "2026-12-11T11:00"
    assert report["current"]["aqi"] is None


def test_weather_failure_still_builds_report(monkeypatch):
    install(
        monkeypatch,
        air_payload(offset=-18000),
        FetchHTTPError("bad", status_code=500),
    )
    report = get_environment_report(10, 20, now=NOW)

    assert len(report["warnings"]) == 1
    assert "weather" in report["warnings"][0]
    assert "FetchHTTPError" in report["warnings"][0]
    first = report["hourly"][0]
    assert first["temperature"] is None
    assert first["aqi"] == 10.0
    # Offset falls back to the surviving air source (-18000).
    assert report["current"] is report["hourly"][1]
    assert report["current"]["time"] == "2026-12-11T05:00"
    assert report["current"]["temperature"] is None
    assert report["current"]["aqi"] == 60.0


def test_surviving_source_without_offset_gives_no_current(monkeypatch):
    install(
        monkeypatch,
        FetchTimeoutError("slow"),
        weather_payload(offset=None),
    )
    report = get_environment_report(10, 20, now=NOW)
    assert report["current"] is None
    assert len(report["warnings"]) == 2
    assert "air_quality" in report["warnings"][0]
    assert "current hour unavailable" in report["warnings"][1]


def test_both_sources_fail(monkeypatch):
    air_error = FetchTimeoutError("air slow")
    weather_error = FetchHTTPError("weather down", status_code=503)
    install(monkeypatch, air_error, weather_error)
    with pytest.raises(AllSourcesUnavailableError) as info:
        get_environment_report(10, 20, now=NOW)
    assert info.value.errors == [air_error, weather_error]
    assert info.value.__cause__ is air_error


def test_unexpected_exception_propagates(monkeypatch):
    error = RuntimeError("boom")
    install(monkeypatch, error, weather_payload())
    with pytest.raises(RuntimeError) as info:
        get_environment_report(10, 20, now=NOW)
    assert info.value is error


def test_empty_result(monkeypatch):
    install(
        monkeypatch,
        air_payload(times=[]),
        weather_payload(times=[]),
    )
    report = get_environment_report(10, 20, now=NOW)
    assert report["hourly"] == []
    assert report["current"] is None


def test_current_hour_positive_offset(monkeypatch):
    install(monkeypatch, air_payload(3600), weather_payload(3600))
    report = get_environment_report(10, 20, now=NOW)
    assert report["current"]["time"] == "2026-12-11T11:00"
    assert report["current"] is report["hourly"][2]
    assert report["warnings"] == []


def test_current_hour_negative_offset(monkeypatch):
    install(monkeypatch, air_payload(-18000), weather_payload(-18000))
    report = get_environment_report(10, 20, now=NOW)
    assert report["current"]["time"] == "2026-12-11T05:00"
    assert report["current"] is report["hourly"][1]


def test_naive_now_is_treated_as_utc(monkeypatch):
    install(monkeypatch, air_payload(3600), weather_payload(3600))
    report = get_environment_report(10, 20, now=datetime(2026, 12, 11, 10, 30))
    assert report["current"]["time"] == "2026-12-11T11:00"


def test_offset_read_from_weather_first(monkeypatch):
    install(monkeypatch, air_payload(-18000), weather_payload(3600))
    report = get_environment_report(10, 20, now=NOW)
    assert report["current"]["time"] == "2026-12-11T11:00"


def test_offset_falls_back_to_air(monkeypatch):
    install(monkeypatch, air_payload(-18000), weather_payload(None))
    report = get_environment_report(10, 20, now=NOW)
    assert report["current"]["time"] == "2026-12-11T05:00"


def test_bool_offset_is_not_accepted(monkeypatch):
    install(monkeypatch, air_payload(-18000), weather_payload(True))
    report = get_environment_report(10, 20, now=NOW)
    assert report["current"]["time"] == "2026-12-11T05:00"


def test_missing_offset_everywhere(monkeypatch):
    install(monkeypatch, air_payload(None), weather_payload(None))
    report = get_environment_report(10, 20, now=NOW)
    assert report["current"] is None
    assert len(report["warnings"]) == 1
    assert len(report["hourly"]) == 3


def test_no_matching_hour(monkeypatch):
    install(monkeypatch, air_payload(7200), weather_payload(7200))  # key 12:00
    report = get_environment_report(10, 20, now=NOW)
    assert report["current"] is None
    assert len(report["warnings"]) == 1
    assert [h["time"] for h in report["hourly"]] == TIMES
    assert report["latitude"] == 10.0


def test_now_none_uses_current_time(monkeypatch):
    install(monkeypatch, air_payload(), weather_payload())
    report = get_environment_report(10, 20)
    assert set(report) == {"latitude", "longitude", "current", "hourly", "warnings"}
    assert len(report["hourly"]) == 3
