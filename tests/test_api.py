"""Tests for app/api.py using FastAPI's TestClient.

No real server and no network. For most tests the pipeline function is replaced
by a fake. Tests of invalid coordinates use the real pipeline, which fails
before any fetch, and a guard makes sure no HTTP request is ever sent.
"""

import inspect
import logging
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import data_fetcher, pipeline
from app.api import app, create_app
from app.errors import (
    AllSourcesUnavailableError,
    ConfigurationError,
    DataFetchError,
    FetchHTTPError,
    FetchTimeoutError,
    InvalidCoordinatesError,
    MalformedResponseError,
)
from app.models import EnvironmentReport, ErrorResponse

LOGGER_NAME = "silent_signals.api"


# --- Helpers ---------------------------------------------------------------


def make_report(warnings=None, current=True):
    """Build a small report dict with the keys of EnvironmentReport."""
    hour = {
        "time": "2024-06-01T12:00",
        "aqi": 42.0,
        "aqi_category": "Good",
        "temperature": 21.5,
        "uv_index": 3.0,
        "recommendations": ["Enjoy the outdoors."],
    }
    return {
        "latitude": 52.52,
        "longitude": 13.41,
        "current": hour if current else None,
        "hourly": [hour],
        "warnings": warnings or [],
    }


class FakePipeline:
    """Stands in for get_environment_report and records every call."""

    def __init__(self, result=None, error=None):
        self.result = result if result is not None else make_report()
        self.error = error
        self.calls = []  # list of (args, kwargs)

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.error is not None:
            raise self.error
        return self.result


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def install_fake(monkeypatch):
    """Return a function that installs a FakePipeline and returns it."""

    def install(result=None, error=None):
        fake = FakePipeline(result=result, error=error)
        monkeypatch.setattr(pipeline, "get_environment_report", fake)
        return fake

    return install


@pytest.fixture
def no_network(monkeypatch):
    """Fail the test if anything tries to send an HTTP request."""

    def fail(*args, **kwargs):
        pytest.fail("requests.get must not be called")

    monkeypatch.setattr(data_fetcher.requests, "get", fail)


def assert_error_envelope(response, status, code):
    """Check status, the exact envelope shape and the ErrorResponse model."""
    assert response.status_code == status
    body = response.json()
    assert list(body.keys()) == ["error"]
    assert sorted(body["error"].keys()) == ["code", "message"]
    assert body["error"]["code"] == code
    ErrorResponse.model_validate(body)
    return body["error"]["message"]


# --- Health ----------------------------------------------------------------


def test_health_returns_ok_and_does_not_call_pipeline(client, install_fake):
    fake = install_fake()
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert fake.calls == []


# --- Successful reports ----------------------------------------------------


def test_report_passes_two_float_arguments_and_no_now(client, install_fake):
    fake = install_fake()
    response = client.get("/report", params={"latitude": "52.52", "longitude": "13"})
    assert response.status_code == 200
    assert len(fake.calls) == 1
    args, kwargs = fake.calls[0]
    assert len(args) == 2
    assert kwargs == {}
    assert args == (52.52, 13.0)
    assert all(isinstance(value, float) for value in args)


def test_report_body_equals_pipeline_result_and_validates(client, install_fake):
    report = make_report()
    install_fake(result=report)
    response = client.get("/report", params={"latitude": 52.52, "longitude": 13.41})
    assert response.status_code == 200
    assert response.json() == report
    EnvironmentReport.model_validate(response.json())


def test_report_with_warnings_is_still_200(client, install_fake):
    report = make_report(warnings=["Air quality data unavailable."])
    install_fake(result=report)
    response = client.get("/report", params={"latitude": 1, "longitude": 2})
    assert response.status_code == 200
    assert response.json()["warnings"] == ["Air quality data unavailable."]


def test_report_with_no_current_returns_null(client, install_fake):
    install_fake(result=make_report(current=False))
    response = client.get("/report", params={"latitude": 1, "longitude": 2})
    assert response.status_code == 200
    assert response.json()["current"] is None


# --- Errors raised by the pipeline -----------------------------------------


def test_invalid_coordinates_error_gives_422(client, install_fake):
    message = "latitude must be a number between -90 and 90, got 95.0"
    install_fake(error=InvalidCoordinatesError(message))
    response = client.get("/report", params={"latitude": 95, "longitude": 0})
    assert assert_error_envelope(response, 422, "invalid_coordinates") == message


def test_configuration_error_hides_details(client, install_fake):
    install_fake(
        error=ConfigurationError(
            "SILENT_SIGNALS_TIMEOUT_SECONDS must be positive, got 'secret-value'"
        )
    )
    response = client.get("/report", params={"latitude": 1, "longitude": 2})
    message = assert_error_envelope(response, 500, "configuration_error")
    assert message == "The server is not configured correctly."
    assert "SILENT_SIGNALS" not in response.text
    assert "secret-value" not in response.text


@pytest.mark.parametrize(
    "errors, status, code",
    [
        ([FetchTimeoutError("t1"), FetchTimeoutError("t2")], 504, "upstream_timeout"),
        ([FetchTimeoutError("t1")], 504, "upstream_timeout"),
        ([FetchTimeoutError("t1"), FetchHTTPError("h", 500)], 502, "upstream_unavailable"),
        ([MalformedResponseError("m"), FetchHTTPError("h", 503)], 502, "upstream_unavailable"),
        ([], 502, "upstream_unavailable"),
    ],
)
def test_all_sources_unavailable_maps_to_504_or_502(
    client, install_fake, errors, status, code
):
    install_fake(error=AllSourcesUnavailableError("everything failed", errors=errors))
    response = client.get("/report", params={"latitude": 1, "longitude": 2})
    assert_error_envelope(response, status, code)


@pytest.mark.parametrize(
    "error",
    [
        DataFetchError("https://secret.example/x failed"),
        FetchHTTPError("https://secret.example/x failed", 500, "Server Error"),
        MalformedResponseError("https://secret.example/x failed"),
    ],
    ids=["DataFetchError", "FetchHTTPError", "MalformedResponseError"],
)
def test_other_fetch_errors_give_502_upstream_error(client, install_fake, error):
    install_fake(error=error)
    response = client.get("/report", params={"latitude": 1, "longitude": 2})
    assert_error_envelope(response, 502, "upstream_error")
    assert "secret.example" not in response.text


@pytest.mark.parametrize(
    "errors",
    [
        [FetchTimeoutError("https://secret.example/x failed")],
        [FetchHTTPError("https://secret.example/x failed", 500)],
        [],
    ],
)
def test_upstream_bodies_do_not_leak_exception_text(client, install_fake, errors):
    install_fake(
        error=AllSourcesUnavailableError("https://secret.example/x failed", errors)
    )
    response = client.get("/report", params={"latitude": 1, "longitude": 2})
    assert response.status_code in (502, 504)
    assert "secret.example" not in response.text
    assert "failed" not in response.text


def test_unexpected_exception_gives_plain_500_without_text(install_fake):
    install_fake(error=RuntimeError("boom-secret"))
    quiet_client = TestClient(app, raise_server_exceptions=False)
    response = quiet_client.get("/report", params={"latitude": 1, "longitude": 2})
    assert response.status_code == 500
    assert "boom-secret" not in response.text


# --- Request validation (real FastAPI parsing) -----------------------------


@pytest.mark.parametrize(
    "params, named",
    [
        ({}, ["latitude", "longitude"]),
        ({"latitude": "52.5"}, ["longitude"]),
        ({"longitude": "13.4"}, ["latitude"]),
        ({"latitude": "abc", "longitude": "13.4"}, ["latitude"]),
        ({"latitude": "", "longitude": "13.4"}, ["latitude"]),
        ({"latitude": "52.5", "longitude": "xyz"}, ["longitude"]),
        ({"latitude": "abc", "longitude": "xyz"}, ["latitude", "longitude"]),
    ],
)
def test_missing_or_non_numeric_parameters_give_invalid_request(
    client, install_fake, no_network, params, named
):
    fake = install_fake()
    response = client.get("/report", params=params)
    message = assert_error_envelope(response, 422, "invalid_request")
    for name in named:
        assert name in message
    for raw in ("abc", "xyz"):
        assert raw not in message
    assert fake.calls == []


@pytest.mark.parametrize(
    "latitude, longitude",
    [
        ("nan", "0"),
        ("0", "nan"),
        ("inf", "0"),
        ("0", "-inf"),
        ("95", "0"),
        ("-95", "0"),
        ("0", "181"),
    ],
)
def test_bad_coordinates_with_real_pipeline_give_invalid_coordinates(
    client, no_network, latitude, longitude
):
    response = client.get(
        "/report", params={"latitude": latitude, "longitude": longitude}
    )
    assert_error_envelope(response, 422, "invalid_coordinates")


# --- OpenAPI ---------------------------------------------------------------


@pytest.fixture
def schema(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    return response.json()


def test_openapi_has_paths_and_metadata(schema):
    assert "/health" in schema["paths"]
    assert "/report" in schema["paths"]
    assert schema["info"]["title"]
    assert schema["info"]["version"]
    assert schema["info"]["description"]


def test_openapi_report_responses_reference_models(schema):
    operation = schema["paths"]["/report"]["get"]
    responses = operation["responses"]
    assert set(responses) == {"200", "422", "500", "502", "504"}

    def ref(code):
        return responses[code]["content"]["application/json"]["schema"]["$ref"]

    assert ref("200").endswith("/EnvironmentReport")
    for code in ("422", "500", "502", "504"):
        assert ref(code).endswith("/ErrorResponse")


def test_openapi_report_parameters_are_required_numbers(schema):
    parameters = {p["name"]: p for p in schema["paths"]["/report"]["get"]["parameters"]}
    assert set(parameters) == {"latitude", "longitude"}
    for parameter in parameters.values():
        assert parameter["required"] is True
        assert parameter["schema"]["type"] == "number"


def test_openapi_report_description_states_ranges(schema):
    description = schema["paths"]["/report"]["get"]["description"]
    assert "-90 to 90" in description
    assert "-180 to 180" in description


# --- Endpoints are plain functions -----------------------------------------


def test_endpoints_are_not_coroutines():
    endpoints = {route.path: route.endpoint for route in app.routes if hasattr(route, "endpoint")}
    assert "/report" in endpoints and "/health" in endpoints
    assert not inspect.iscoroutinefunction(endpoints["/report"])
    assert not inspect.iscoroutinefunction(endpoints["/health"])


# --- Logging ---------------------------------------------------------------


def api_records(caplog, minimum=logging.WARNING):
    return [
        r for r in caplog.records if r.name == LOGGER_NAME and r.levelno >= minimum
    ]


@pytest.mark.parametrize(
    "error",
    [
        AllSourcesUnavailableError("down", [FetchHTTPError("h", 500)]),
        AllSourcesUnavailableError("down", [FetchTimeoutError("t")]),
        FetchHTTPError("odd", 500),
        ConfigurationError("SILENT_SIGNALS_FORECAST_DAYS bad"),
    ],
    ids=["502", "504", "upstream_error", "configuration"],
)
def test_server_side_errors_are_logged_with_traceback(
    client, install_fake, caplog, error
):
    install_fake(error=error)
    with caplog.at_level(logging.DEBUG, logger=LOGGER_NAME):
        response = client.get("/report", params={"latitude": 1, "longitude": 2})
    assert response.status_code >= 500
    records = api_records(caplog, logging.ERROR)
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR
    assert records[0].exc_info


def test_report_with_warnings_logs_a_warning(client, install_fake, caplog):
    install_fake(result=make_report(warnings=["Weather data unavailable."]))
    with caplog.at_level(logging.DEBUG, logger=LOGGER_NAME):
        client.get("/report", params={"latitude": 1, "longitude": 2})
    records = api_records(caplog)
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    assert "Weather data unavailable." in records[0].getMessage()


def test_clean_report_logs_nothing_at_warning_level(client, install_fake, caplog):
    install_fake()
    with caplog.at_level(logging.DEBUG, logger=LOGGER_NAME):
        client.get("/report", params={"latitude": 1, "longitude": 2})
    assert api_records(caplog) == []


def test_invalid_coordinates_log_no_error(client, install_fake, caplog):
    install_fake(error=InvalidCoordinatesError("latitude bad"))
    with caplog.at_level(logging.DEBUG, logger=LOGGER_NAME):
        client.get("/report", params={"latitude": 95, "longitude": 0})
    assert api_records(caplog) == []


# --- Structure -------------------------------------------------------------


def test_create_app_returns_independent_instances():
    first = create_app()
    second = create_app()
    assert isinstance(first, FastAPI)
    assert isinstance(second, FastAPI)
    assert first is not second


@pytest.mark.parametrize(
    "name",
    [
        "classifier",
        "recommendations",
        "environment_engine",
        "data_processor",
        "validation",
        "pipeline",
        "constants",
        "errors",
        "config",
        "data_fetcher",
    ],
)
def test_core_modules_do_not_import_the_web_layer(name):
    source = (Path(__file__).resolve().parent.parent / "app" / f"{name}.py").read_text(
        encoding="utf-8"
    )
    for forbidden in ("fastapi", "starlette", "app.api"):
        assert forbidden not in source
