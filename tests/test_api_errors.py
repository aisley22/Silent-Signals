"""Error responses of the API (requirements 3 and 4).

Every error must use the envelope {"error": {"code", "message"}}, must never
leak exception text or tracebacks, and every code in ERROR_CODES must be
produced by at least one case. No network is used: the pipeline function is
replaced by a fake.
"""

from http import HTTPStatus

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import pipeline
from app.api import ERROR_CODES, INTERNAL_MESSAGE, app, create_app
from app.errors import (
    AllSourcesUnavailableError,
    ConfigurationError,
    DataFetchError,
    FetchHTTPError,
    FetchTimeoutError,
    InvalidCoordinatesError,
    MalformedResponseError,
)
from app.models import ErrorResponse

PARAMS = {"latitude": 1, "longitude": 2}


# --- Helpers ---------------------------------------------------------------


def install_fake(monkeypatch, result=None, error=None):
    """Replace the pipeline function with one that returns or raises."""

    def fake(*args, **kwargs):
        if error is not None:
            raise error
        return result

    monkeypatch.setattr(pipeline, "get_environment_report", fake)


def quiet_client(application=app):
    """A client that returns 500 responses instead of re-raising."""
    return TestClient(application, raise_server_exceptions=False)


def check_envelope(response, status, code, message=None):
    """Shared checks for every error response. Returns the message."""
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert list(body.keys()) == ["error"]
    assert sorted(body["error"].keys()) == ["code", "message"]
    ErrorResponse.model_validate(body)
    assert body["error"]["code"] == code
    assert code in ERROR_CODES
    if message is not None:
        assert body["error"]["message"] == message
    assert "Traceback" not in response.text
    assert 'File "' not in response.text
    return body["error"]["message"]


def get_report(monkeypatch, error=None, result=None):
    install_fake(monkeypatch, result=result, error=error)
    return quiet_client().get("/report", params=PARAMS)


def app_with_route(path, exc):
    """A fresh app with one extra route that raises exc."""
    fresh = create_app()

    @fresh.get(path)
    def boom():
        raise exc

    return fresh


VALID_REPORT = {
    "latitude": 1.0,
    "longitude": 2.0,
    "current": None,
    "hourly": [],
    "warnings": [],
}


# --- Table of cases: one per error code at least ----------------------------


def case_invalid_request(mp):
    install_fake(mp, result=VALID_REPORT)
    return quiet_client().get("/report", params={"latitude": "abc"})


def case_invalid_coordinates(mp):
    return get_report(mp, error=InvalidCoordinatesError("latitude is bad"))


def case_configuration(mp):
    return get_report(mp, error=ConfigurationError("SILENT_SIGNALS_X secret"))


def case_timeout(mp):
    errors = [FetchTimeoutError("t1"), FetchTimeoutError("t2")]
    return get_report(mp, error=AllSourcesUnavailableError("down", errors))


def case_unavailable(mp):
    errors = [FetchTimeoutError("t1"), FetchHTTPError("h", 500)]
    return get_report(mp, error=AllSourcesUnavailableError("down", errors))


def case_upstream_error(mp):
    return get_report(mp, error=DataFetchError("https://secret.example failed"))


def case_not_found(mp):
    return quiet_client().get("/nope")


def case_method_not_allowed(mp):
    return quiet_client().post("/report", params=PARAMS)


def case_http_error(mp):
    fresh = app_with_route("/boom400", HTTPException(400, detail="SECRET detail"))
    return quiet_client(fresh).get("/boom400")


def case_internal_error(mp):
    return get_report(mp, error=RuntimeError("boom-secret /path/file.py"))


CASES = [
    ("invalid_request", case_invalid_request, 422, "invalid_request"),
    ("invalid_coordinates", case_invalid_coordinates, 422, "invalid_coordinates"),
    ("configuration", case_configuration, 500, "configuration_error"),
    ("timeout", case_timeout, 504, "upstream_timeout"),
    ("unavailable", case_unavailable, 502, "upstream_unavailable"),
    ("upstream_error", case_upstream_error, 502, "upstream_error"),
    ("not_found", case_not_found, 404, "not_found"),
    ("method_not_allowed", case_method_not_allowed, 405, "method_not_allowed"),
    ("http_error", case_http_error, 400, "http_error"),
    ("internal_error", case_internal_error, 500, "internal_error"),
]


def test_cases_cover_every_error_code():
    assert {code for *_, code in CASES} == set(ERROR_CODES)


@pytest.mark.parametrize(
    "make_response, status, code",
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_every_case_uses_the_envelope(monkeypatch, make_response, status, code):
    check_envelope(make_response(monkeypatch), status, code)


# --- Unknown paths and wrong methods ---------------------------------------


def test_unknown_path_gives_404(monkeypatch):
    response = quiet_client().get("/nope")
    check_envelope(response, 404, "not_found", "Not Found")


@pytest.mark.parametrize(
    "method, path",
    [("post", "/report"), ("post", "/health"), ("put", "/report")],
)
def test_wrong_method_gives_405_with_allow_header(method, path):
    response = getattr(quiet_client(), method)(path)
    check_envelope(response, 405, "method_not_allowed", "Method Not Allowed")
    assert "GET" in response.headers["allow"]


# --- Other HTTP errors raised inside the app -------------------------------


def test_http_exception_detail_is_not_leaked():
    fresh = app_with_route("/boom400", HTTPException(400, detail="SECRET internal detail"))
    response = quiet_client(fresh).get("/boom400")
    check_envelope(response, 400, "http_error", "Bad Request")
    assert "SECRET" not in response.text


@pytest.mark.parametrize("status", [403, 418, 429])
def test_other_statuses_use_standard_phrase(status):
    fresh = app_with_route("/boom", HTTPException(status, detail="SECRET"))
    response = quiet_client(fresh).get("/boom")
    check_envelope(response, status, "http_error", HTTPStatus(status).phrase)
    assert "SECRET" not in response.text


def test_exception_headers_are_kept():
    exc = StarletteHTTPException(401, detail="SECRET", headers={"WWW-Authenticate": "Bearer"})
    fresh = app_with_route("/boom", exc)
    response = quiet_client(fresh).get("/boom")
    check_envelope(response, 401, "http_error", "Unauthorized")
    assert response.headers["www-authenticate"] == "Bearer"


# --- Unexpected exceptions --------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("boom-secret /path/file.py"),
        KeyError("boom-secret"),
        ZeroDivisionError("boom-secret"),
    ],
    ids=["RuntimeError", "KeyError", "ZeroDivisionError"],
)
def test_unexpected_exception_gives_plain_500(monkeypatch, error):
    response = get_report(monkeypatch, error=error)
    check_envelope(response, 500, "internal_error", INTERNAL_MESSAGE)
    assert INTERNAL_MESSAGE == "An internal error occurred."
    for text in ("boom-secret", type(error).__name__, ".py"):
        assert text not in response.text


# --- Response does not match the model -------------------------------------


BAD_HOUR = {
    "time": "2024-06-01T12:00",
    "aqi": 42.0,
    "aqi_category": "Bogus",
    "temperature": 20.0,
    "uv_index": 1.0,
    "recommendations": [],
}


@pytest.mark.parametrize(
    "result",
    [
        {"latitude": 1.0},
        {**VALID_REPORT, "current": BAD_HOUR},
        {**VALID_REPORT, "extra_field": 1},
        {**VALID_REPORT, "latitude": "not a number"},
    ],
    ids=["missing_fields", "bad_category", "extra_field", "bad_type"],
)
def test_bad_pipeline_result_gives_500(monkeypatch, result):
    response = get_report(monkeypatch, result=result)
    check_envelope(response, 500, "internal_error", INTERNAL_MESSAGE)
    assert "Bogus" not in response.text


# --- Request validation still works ----------------------------------------


@pytest.mark.parametrize(
    "params, named",
    [
        ({}, ["latitude", "longitude"]),
        ({"latitude": "abc", "longitude": "2"}, ["latitude"]),
        ({"latitude": "", "longitude": "2"}, ["latitude"]),
        ({"latitude": "1", "longitude": ""}, ["longitude"]),
    ],
)
def test_invalid_request_is_not_captured_by_catch_all(monkeypatch, params, named):
    install_fake(monkeypatch, result=VALID_REPORT)
    response = quiet_client().get("/report", params=params)
    message = check_envelope(response, 422, "invalid_request")
    for name in named:
        assert name in message
    assert "abc" not in message


# --- Existing error behaviour is unchanged ---------------------------------


def test_invalid_coordinates_keeps_its_message(monkeypatch):
    message = "latitude must be between -90 and 90, got 95.0"
    response = get_report(monkeypatch, error=InvalidCoordinatesError(message))
    check_envelope(response, 422, "invalid_coordinates", message)


def test_configuration_error_message_is_fixed(monkeypatch):
    error = ConfigurationError("SILENT_SIGNALS_TIMEOUT is 'secret-value'")
    response = get_report(monkeypatch, error=error)
    check_envelope(
        response, 500, "configuration_error", "The server is not configured correctly."
    )
    assert "secret" not in response.text


@pytest.mark.parametrize(
    "errors, status, code",
    [
        ([FetchTimeoutError("a"), FetchTimeoutError("b")], 504, "upstream_timeout"),
        ([FetchTimeoutError("a"), FetchHTTPError("b", 500)], 502, "upstream_unavailable"),
    ],
)
def test_all_sources_unavailable(monkeypatch, errors, status, code):
    error = AllSourcesUnavailableError("https://secret.example failed", errors)
    response = get_report(monkeypatch, error=error)
    check_envelope(response, status, code)
    assert "secret.example" not in response.text


@pytest.mark.parametrize(
    "error",
    [
        DataFetchError("https://secret.example failed"),
        FetchHTTPError("https://secret.example failed", 500, "Server Error"),
        MalformedResponseError("https://secret.example failed"),
    ],
    ids=["DataFetchError", "FetchHTTPError", "MalformedResponseError"],
)
def test_single_fetch_errors_give_upstream_error(monkeypatch, error):
    response = get_report(monkeypatch, error=error)
    check_envelope(response, 502, "upstream_error")
    assert "secret.example" not in response.text
