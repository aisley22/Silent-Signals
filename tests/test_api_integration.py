"""End-to-end API tests.

Only ``requests.get`` is replaced (see tests/http_fakes.py). The API, pipeline,
fetcher, processor, engine and config all run for real.
"""

import pytest
import requests
from fastapi.testclient import TestClient
from http_fakes import AIR, TIMES, WEATHER, install_fake, make_now

from app import data_fetcher, pipeline
from app.api import app
from app.constants import AIR_QUALITY_FIELDS, WEATHER_FIELDS
from app.models import EnvironmentReport, ErrorResponse

LAT, LON = 52.52, 13.41
URL = f"/report?latitude={LAT}&longitude={LON}"
AIR_URL = data_fetcher.AIR_QUALITY_URL
WEATHER_URL = data_fetcher.WEATHER_URL
HTTP_500 = (500, {"error": True, "reason": "secret upstream detail"})


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def fixed_now(monkeypatch):
    """Call the real pipeline, but with a clock inside the fixture hour."""
    original = pipeline.get_environment_report

    def wrapper(latitude, longitude, now=None):
        return original(latitude, longitude, now=make_now())

    monkeypatch.setattr(pipeline, "get_environment_report", wrapper)


def assert_error(response, status, code):
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    ErrorResponse.model_validate(body)
    assert body["error"]["code"] == code
    text = response.text.lower()
    assert "open-meteo" not in text
    assert "secret upstream detail" not in text
    return body


def test_full_report(client, monkeypatch, fixed_now):
    install_fake(monkeypatch)
    response = client.get(URL)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    EnvironmentReport.model_validate(body)
    assert set(body) == {"latitude", "longitude", "current", "hourly", "warnings"}
    assert body["latitude"] == LAT and body["longitude"] == LON
    assert [h["time"] for h in body["hourly"]] == TIMES
    assert body["warnings"] == []
    assert body["current"] == body["hourly"][10]


def test_report_shape_with_real_clock(client, monkeypatch):
    install_fake(monkeypatch)
    response = client.get(URL)

    assert response.status_code == 200
    body = response.json()
    EnvironmentReport.model_validate(body)
    assert set(body) == {"latitude", "longitude", "current", "hourly", "warnings"}
    assert [h["time"] for h in body["hourly"]] == TIMES
    assert isinstance(body["warnings"], list)
    if body["current"] is None:
        assert any("current hour unavailable" in w for w in body["warnings"])


def test_upstream_requests(client, monkeypatch, fixed_now):
    fake = install_fake(monkeypatch)
    client.get(URL)

    assert len(fake.calls) == 2
    by_url = {url: (params, timeout) for url, params, timeout in fake.calls}
    for url, fields in ((AIR_URL, AIR_QUALITY_FIELDS), (WEATHER_URL, WEATHER_FIELDS)):
        params, timeout = by_url[url]
        assert params["hourly"] == fields
        assert params["forecast_days"] == 1
        assert params["timezone"] == "auto"
        assert params["latitude"] == LAT and isinstance(params["latitude"], float)
        assert params["longitude"] == LON and isinstance(params["longitude"], float)
        assert timeout == 20


def test_air_quality_timeout_gives_partial_report(client, monkeypatch, fixed_now):
    install_fake(monkeypatch, {AIR_URL: requests.exceptions.Timeout("slow")})
    response = client.get(URL)

    assert response.status_code == 200
    body = response.json()
    EnvironmentReport.model_validate(body)
    assert len(body["warnings"]) == 1
    assert "air_quality" in body["warnings"][0]
    assert "FetchTimeoutError" in body["warnings"][0]
    assert len(body["hourly"]) == len(TIMES)
    for h in body["hourly"]:
        assert h["aqi"] is None
        assert h["temperature"] is not None
    assert body["current"] is not None


def test_weather_http_error_gives_partial_report(client, monkeypatch, fixed_now):
    install_fake(monkeypatch, {WEATHER_URL: HTTP_500})
    response = client.get(URL)

    assert response.status_code == 200
    body = response.json()
    EnvironmentReport.model_validate(body)
    assert len(body["warnings"]) == 1
    assert "weather" in body["warnings"][0]
    assert "FetchHTTPError" in body["warnings"][0]
    assert "secret upstream detail" not in response.text
    for h in body["hourly"]:
        assert h["temperature"] is None
        assert h["aqi"] is not None


def test_both_timeouts_give_504(client, monkeypatch):
    install_fake(monkeypatch, {
        AIR_URL: requests.exceptions.Timeout("slow"),
        WEATHER_URL: requests.exceptions.Timeout("slow"),
    })
    assert_error(client.get(URL), 504, "upstream_timeout")


def test_both_http_errors_give_502(client, monkeypatch):
    install_fake(monkeypatch, {AIR_URL: HTTP_500, WEATHER_URL: HTTP_500})
    assert_error(client.get(URL), 502, "upstream_unavailable")


def test_timeout_and_http_error_give_502(client, monkeypatch):
    install_fake(monkeypatch, {
        AIR_URL: requests.exceptions.Timeout("slow"),
        WEATHER_URL: HTTP_500,
    })
    assert_error(client.get(URL), 502, "upstream_unavailable")


@pytest.mark.parametrize(
    "query, code",
    [
        ("latitude=95&longitude=0", "invalid_coordinates"),
        ("latitude=abc&longitude=0", "invalid_request"),
        ("latitude=nan&longitude=0", "invalid_coordinates"),
    ],
)
def test_invalid_coordinates_give_422_without_fetching(client, monkeypatch, query, code):
    fake = install_fake(monkeypatch)
    response = client.get(f"/report?{query}")

    assert_error(response, 422, code)
    assert fake.calls == []


def test_invalid_setting_gives_500(client, monkeypatch):
    fake = install_fake(monkeypatch)
    monkeypatch.setenv("SILENT_SIGNALS_TIMEOUT_SECONDS", "abc")
    response = client.get(URL)

    body = assert_error(response, 500, "configuration_error")
    assert "SILENT_SIGNALS" not in response.text
    assert body["error"]["message"] == "The server is not configured correctly."
    assert fake.calls == []
