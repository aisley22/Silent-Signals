"""Live end-to-end test of GET /report against the real Open-Meteo API.

Opt-in only. Skipped unless RUN_LIVE_TESTS=1 (the skip is done by the hook in
tests/conftest.py). In PowerShell:

    $env:RUN_LIVE_TESTS="1"; pytest -m live

Budget: this module makes ONE request to /report, which causes 2 upstream
calls (air quality and weather). tests/test_live_smoke.py makes 2 more, so
the whole live session uses 4 calls (LIVE_BUDGET in tests/live_support.py).

Outcomes carry one of two labels:
    INFRASTRUCTURE FAILURE: Open-Meteo or the network is unavailable (skip).
    APPLICATION FAILURE: our code or the upstream format is wrong (fail).

These tests never run in CI or ordinary runs. The network guard in
conftest.py exempts tests marked "live". Importing this module makes no
requests.
"""

import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import data_fetcher
from app.api import app
from app.config import get_settings
from app.constants import AIR_QUALITY_FIELDS, WEATHER_FIELDS
from app.models import EnvironmentReport

from http_fakes import AIR, WEATHER
from live_support import (
    LIVE_BUDGET,
    RecordingGet,
    apply_verdict,
    calls_made,
    classify_run,
    structure_problems,
)

pytestmark = pytest.mark.live

LATITUDE = 52.52
LONGITUDE = 13.41
TIME_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
CATEGORIES = {
    "Good",
    "Moderate",
    "Unhealthy for Sensitive Groups",
    "Unhealthy",
    "Very Unhealthy",
    "Hazardous",
    "Unknown",
}


@pytest.fixture(scope="module")
def live_run():
    """Call /report once for the sample location and record upstream calls."""
    recorder = RecordingGet()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(data_fetcher.requests, "get", recorder)
        response = TestClient(app).get(
            "/report", params={"latitude": LATITUDE, "longitude": LONGITUDE}
        )
    return SimpleNamespace(response=response, calls=recorder.calls)


def _check_verdict(live_run):
    apply_verdict(classify_run(live_run.calls, live_run.response.status_code))


def test_api_response_is_valid_report(live_run):
    _check_verdict(live_run)
    response = live_run.response
    assert response.status_code == 200
    assert "json" in response.headers["content-type"]
    body = response.json()
    EnvironmentReport.model_validate(body)
    assert len(body["hourly"]) > 0
    for entry in body["hourly"]:
        assert TIME_PATTERN.match(entry["time"]), entry["time"]
        assert entry["aqi_category"] in CATEGORIES
    assert isinstance(body["warnings"], list)


def test_current_hour_or_explained(live_run):
    _check_verdict(live_run)
    body = live_run.response.json()
    if body["current"] is None:
        assert any(
            w.startswith("current hour unavailable") for w in body["warnings"]
        )
    else:
        assert body["current"] in body["hourly"]


def test_upstream_request_encoding(live_run):
    _check_verdict(live_run)
    settings = get_settings()
    assert len(live_run.calls) == 2
    air, weather = live_run.calls
    assert air.url == settings.air_quality_url
    assert weather.url == settings.weather_url
    for call, fields in ((air, AIR_QUALITY_FIELDS), (weather, WEATHER_FIELDS)):
        assert call.params["hourly"] == list(fields)
        assert call.params["latitude"] == LATITUDE
        assert call.params["longitude"] == LONGITUDE
        assert isinstance(call.params["latitude"], float)
        assert isinstance(call.params["longitude"], float)
        assert call.params["timezone"] == "auto"
        assert call.params["forecast_days"] == settings.forecast_days
        assert call.timeout == settings.timeout_seconds


def _assert_structure(call, fixture, fields):
    problems = structure_problems(
        call.body, fixture, fields, get_settings().forecast_days
    )
    assert problems == [], (
        "APPLICATION FAILURE: upstream structure changed: " + "; ".join(problems)
    )


def test_air_quality_structure_matches_fixture(live_run):
    _check_verdict(live_run)
    _assert_structure(live_run.calls[0], AIR, AIR_QUALITY_FIELDS)


def test_weather_structure_matches_fixture(live_run):
    _check_verdict(live_run)
    _assert_structure(live_run.calls[1], WEATHER, WEATHER_FIELDS)


def test_budget_not_exceeded(live_run):
    _check_verdict(live_run)
    assert len(live_run.calls) <= 2
    assert calls_made() <= LIVE_BUDGET
