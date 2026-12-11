"""HTTP-level integration tests.

Only ``requests.get`` is replaced. It returns real, saved Open-Meteo
responses (tests/fixtures). Everything else in the app runs for real.
"""

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

from app import data_fetcher
from app.classifier import classify_aqi
from app.constants import AIR_QUALITY_FIELDS, WEATHER_FIELDS
from app.errors import AllSourcesUnavailableError, ConfigurationError
from app.models import EnvironmentReport
from app.pipeline import get_environment_report

FIXTURES = Path(__file__).parent / "fixtures"
LAT, LON = 52.52, 13.41
CATEGORIES = {
    "Good",
    "Moderate",
    "Unhealthy for Sensitive Groups",
    "Unhealthy",
    "Very Unhealthy",
    "Hazardous",
    "Unknown",
}


def load_fixture(name):
    with open(FIXTURES / name, encoding="utf-8") as f:
        return json.load(f)


AIR = load_fixture("air_quality_response.json")
WEATHER = load_fixture("weather_response.json")
TIMES = AIR["hourly"]["time"]


def make_now(index=10):
    """A UTC time inside the fixture hour at ``index`` (no fixed date)."""
    local = datetime.fromisoformat(TIMES[index])
    offset = WEATHER["utc_offset_seconds"]
    utc = (local - timedelta(seconds=offset)).replace(tzinfo=timezone.utc)
    return utc + timedelta(minutes=30)


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return copy.deepcopy(self._body)


class FakeGet:
    """Stand-in for requests.get. Records calls; supports overrides.

    overrides maps a URL to an Exception (raised), or to a
    (status_code, body) tuple, or to a plain body (returned with 200).
    """

    def __init__(self, overrides=None):
        self.calls = []
        self.overrides = overrides or {}

    def __call__(self, url, params=None, timeout=None, **kwargs):
        self.calls.append((url, params, timeout))
        if url in self.overrides:
            override = self.overrides[url]
            if isinstance(override, Exception):
                raise override
            if isinstance(override, tuple):
                return FakeResponse(*override)
            return FakeResponse(200, override)
        body = AIR if url == data_fetcher.AIR_QUALITY_URL else WEATHER
        return FakeResponse(200, body)


@pytest.fixture
def install_fake(monkeypatch):
    def install(overrides=None):
        fake = FakeGet(overrides)
        monkeypatch.setattr(data_fetcher.requests, "get", fake)
        return fake

    return install


def run(install_fake, overrides=None):
    fake = install_fake(overrides)
    report = get_environment_report(LAT, LON, now=make_now())
    return report, fake


# 1. Fixture structure
@pytest.mark.parametrize(
    "data, fields",
    [(AIR, AIR_QUALITY_FIELDS), (WEATHER, WEATHER_FIELDS)],
)
def test_fixture_structure(data, fields):
    times = data["hourly"]["time"]
    assert isinstance(times, list) and times
    for field in fields:
        assert isinstance(data["hourly"][field], list)
        assert len(data["hourly"][field]) == len(times)
    offset = data["utc_offset_seconds"]
    assert isinstance(offset, int) and not isinstance(offset, bool)


# 2. Full success
def test_full_success(install_fake):
    report, _ = run(install_fake)

    assert report["warnings"] == []
    assert report["latitude"] == LAT and isinstance(report["latitude"], float)
    assert report["longitude"] == LON and isinstance(report["longitude"], float)

    hourly = report["hourly"]
    assert len(hourly) == len(TIMES)
    assert [h["time"] for h in hourly] == TIMES

    expected_keys = {
        "time", "aqi", "aqi_category", "temperature", "uv_index",
        "recommendations",
    }
    for h in hourly:
        assert set(h) == expected_keys
        assert h["aqi_category"] in CATEGORIES
        assert h["aqi_category"] == classify_aqi(h["aqi"])
        assert isinstance(h["recommendations"], list) and h["recommendations"]
        assert all(isinstance(r, str) for r in h["recommendations"])

    assert report["current"] is hourly[10]
    assert report["current"]["time"] == TIMES[10]
    assert hourly[10]["aqi"] == float(AIR["hourly"]["us_aqi"][10])
    assert hourly[10]["temperature"] == float(
        WEATHER["hourly"]["temperature_2m"][10]
    )
    assert hourly[10]["uv_index"] == float(WEATHER["hourly"]["uv_index"][10])


# 3. Request parameters
def test_request_parameters(install_fake):
    _, fake = run(install_fake)

    assert len(fake.calls) == 2
    by_url = {url: (params, timeout) for url, params, timeout in fake.calls}
    air_params, air_timeout = by_url[data_fetcher.AIR_QUALITY_URL]
    weather_params, weather_timeout = by_url[data_fetcher.WEATHER_URL]

    assert air_params["hourly"] == AIR_QUALITY_FIELDS
    assert weather_params["hourly"] == WEATHER_FIELDS
    for params, timeout in ((air_params, air_timeout),
                            (weather_params, weather_timeout)):
        assert params["forecast_days"] == 1
        assert params["timezone"] == "auto"
        assert params["latitude"] == LAT and isinstance(params["latitude"], float)
        assert params["longitude"] == LON and isinstance(params["longitude"], float)
        assert timeout == 20


# 4. Air-quality timeout
def test_air_quality_timeout(install_fake):
    report, _ = run(
        install_fake,
        {data_fetcher.AIR_QUALITY_URL: requests.exceptions.Timeout("slow")},
    )

    assert len(report["warnings"]) == 1
    assert "air_quality" in report["warnings"][0]
    assert "FetchTimeoutError" in report["warnings"][0]
    assert len(report["hourly"]) == len(TIMES)
    for h in report["hourly"]:
        assert h["aqi"] is None
        assert h["aqi_category"] == "Unknown"
        assert h["temperature"] is not None
    assert report["current"] is not None


# 5. Weather HTTP 500 with a reason
def test_weather_http_500(install_fake):
    reason = "Something secret went wrong"
    report, _ = run(
        install_fake,
        {data_fetcher.WEATHER_URL: (500, {"error": True, "reason": reason})},
    )

    assert len(report["warnings"]) == 1
    warning = report["warnings"][0]
    assert "weather" in warning and "FetchHTTPError" in warning
    assert reason not in warning
    for h in report["hourly"]:
        assert h["temperature"] is None
        assert h["aqi"] is not None
    assert report["current"] is not None


# 6. Both sources fail
def test_both_sources_fail(install_fake):
    fake = install_fake({
        data_fetcher.AIR_QUALITY_URL: requests.exceptions.Timeout("slow"),
        data_fetcher.WEATHER_URL: (500, {"error": True, "reason": "x"}),
    })
    with pytest.raises(AllSourcesUnavailableError) as info:
        get_environment_report(LAT, LON, now=make_now())
    assert len(info.value.errors) == 2
    assert len(fake.calls) == 2


# 7. Body without "hourly"
def test_malformed_body_gives_partial_report(install_fake):
    report, _ = run(install_fake, {data_fetcher.AIR_QUALITY_URL: {"foo": 1}})

    assert len(report["warnings"]) == 1
    assert "MalformedResponseError" in report["warnings"][0]
    assert all(h["aqi"] is None for h in report["hourly"])


# 8. JSON and model checks
def test_report_json_and_model_full(install_fake):
    report, _ = run(install_fake)
    json.dumps(report)
    assert EnvironmentReport.model_validate(report).model_dump() == report


def test_report_json_and_model_partial(install_fake):
    report, _ = run(
        install_fake,
        {data_fetcher.WEATHER_URL: (500, {"error": True, "reason": "x"})},
    )
    json.dumps(report)
    assert EnvironmentReport.model_validate(report).model_dump() == report


# 9. Configuration errors are not hidden as warnings
def test_configuration_error_propagates(install_fake, monkeypatch):
    fake = install_fake()
    monkeypatch.setenv("SILENT_SIGNALS_TIMEOUT_SECONDS", "abc")
    with pytest.raises(ConfigurationError):
        get_environment_report(LAT, LON, now=make_now())
    assert fake.calls == []
