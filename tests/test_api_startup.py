"""Startup checks of the API (Requirements 5.2-5.7).

The app reads its settings once when it starts inside ``with TestClient(app)``.
An invalid setting must stop the startup with a ConfigurationError. A client
used WITHOUT ``with`` does not run startup at all.
"""

import logging

import pytest
from fastapi.testclient import TestClient

from app import data_fetcher, pipeline
from app.api import app, create_app
from app.errors import ConfigurationError

TIMEOUT = "SILENT_SIGNALS_TIMEOUT_SECONDS"
DAYS = "SILENT_SIGNALS_FORECAST_DAYS"
AIR_URL = "SILENT_SIGNALS_AIR_QUALITY_URL"
WEATHER_URL = "SILENT_SIGNALS_WEATHER_URL"

INVALID_SETTINGS = (
    [(TIMEOUT, value) for value in ("abc", "0", "-1", "nan", "inf")]
    + [(DAYS, value) for value in ("0", "8", "x", "2.5")]
    + [(AIR_URL, value) for value in ("ftp://x", "example.com")]
    + [(WEATHER_URL, value) for value in ("ftp://x", "example.com")]
)

VALID_SETTINGS = [
    (TIMEOUT, "5"),
    (DAYS, "3"),
    (AIR_URL, "http://localhost:9999/x"),
    (WEATHER_URL, "http://localhost:9999/x"),
]

# Run every startup test with both the shared app and a fresh app object.
APP_FACTORIES = [pytest.param(lambda: app, id="shared_app"),
                 pytest.param(create_app, id="fresh_app")]


@pytest.fixture(params=APP_FACTORIES)
def the_app(request):
    return request.param()


@pytest.fixture
def no_upstream(monkeypatch):
    """Make any call to requests.get or the pipeline fail the test."""
    calls = []

    def fail_if_called(*args, **kwargs):
        calls.append(args)
        raise AssertionError("upstream call during startup")

    def pipeline_fail(*args, **kwargs):
        calls.append(args)
        raise AssertionError("pipeline called during startup")

    monkeypatch.setattr(data_fetcher.requests, "get", fail_if_called)
    monkeypatch.setattr(pipeline, "get_environment_report", pipeline_fail)
    return calls


def test_default_settings_start_and_health_is_ok(the_app):
    with TestClient(the_app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("name, value", INVALID_SETTINGS)
def test_invalid_setting_stops_startup(the_app, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError) as info:
        with TestClient(the_app):
            pass
    assert name in str(info.value)


@pytest.mark.parametrize("name, value", VALID_SETTINGS)
def test_valid_override_starts(the_app, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with TestClient(the_app) as client:
        assert client.get("/health").status_code == 200


def test_startup_makes_no_upstream_or_pipeline_call(the_app, monkeypatch, no_upstream):
    monkeypatch.setenv(TIMEOUT, "5")
    with TestClient(the_app):
        pass
    assert no_upstream == []


def test_health_does_not_read_settings_after_startup(the_app, monkeypatch):
    monkeypatch.setenv(TIMEOUT, "5")
    with TestClient(the_app) as client:
        monkeypatch.setenv(TIMEOUT, "abc")  # now invalid
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_report_gives_configuration_error_when_setting_breaks_later(
    the_app, monkeypatch
):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("upstream call must not happen")

    monkeypatch.setattr(data_fetcher.requests, "get", fail_if_called)
    monkeypatch.setenv(TIMEOUT, "5")
    with TestClient(the_app) as client:
        monkeypatch.setenv(TIMEOUT, "abc")
        response = client.get("/report?latitude=1&longitude=2")
    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "configuration_error",
            "message": "The server is not configured correctly.",
        }
    }


def test_client_without_context_manager_skips_startup(the_app, monkeypatch):
    monkeypatch.setenv(TIMEOUT, "abc")
    client = TestClient(the_app)  # no "with": the lifespan does not run
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_failed_startup_is_not_logged_by_api_logger(the_app, monkeypatch, caplog):
    monkeypatch.setenv(TIMEOUT, "abc")
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ConfigurationError):
            with TestClient(the_app):
                pass
    assert [r for r in caplog.records if r.name == "silent_signals.api"] == []


def test_fresh_apps_are_independent_objects():
    first, second = create_app(), create_app()
    assert first is not second
    assert first is not app
