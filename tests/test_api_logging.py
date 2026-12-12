"""Logging behaviour of the API (requirements 4.2-4.5).

Server-side errors are logged once at ERROR level with a traceback. Client
errors and clean reports log nothing. Unexpected exceptions are not logged by
the handler: the framework re-raises them and the server logs them.
"""

import logging

import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.api import app
from app.errors import (
    AllSourcesUnavailableError,
    ConfigurationError,
    DataFetchError,
    FetchHTTPError,
    FetchTimeoutError,
    InvalidCoordinatesError,
)

LOGGER_NAME = "silent_signals.api"
PARAMS = {"latitude": 1, "longitude": 2}


def valid_report(warnings=None):
    return {
        "latitude": 1.0,
        "longitude": 2.0,
        "current": None,
        "hourly": [],
        "warnings": warnings or [],
    }


def install_fake(monkeypatch, result=None, error=None):
    def fake(*args, **kwargs):
        if error is not None:
            raise error
        return result

    monkeypatch.setattr(pipeline, "get_environment_report", fake)


def api_records(caplog):
    return [r for r in caplog.records if r.name == LOGGER_NAME]


def request(caplog, method, path, params=None):
    """Send one request and return the records of the API logger."""
    client = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level(logging.DEBUG, logger=LOGGER_NAME):
        getattr(client, method)(path, params=params)
    return api_records(caplog)


@pytest.mark.parametrize(
    "error",
    [
        ConfigurationError("SILENT_SIGNALS_X bad"),
        AllSourcesUnavailableError("down", [FetchTimeoutError("t")]),
        AllSourcesUnavailableError("down", [FetchHTTPError("h", 500)]),
        DataFetchError("odd"),
        FetchHTTPError("odd", 500),
    ],
    ids=["configuration", "timeout", "unavailable", "fetch_error", "http_error"],
)
def test_server_errors_log_one_error_with_traceback(monkeypatch, caplog, error):
    install_fake(monkeypatch, error=error)
    records = request(caplog, "get", "/report", PARAMS)
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR
    assert records[0].exc_info


def test_response_validation_error_logs_one_error(monkeypatch, caplog):
    # Keeps the "warnings" key (the endpoint reads it) but breaks the model.
    install_fake(monkeypatch, result={**valid_report(), "latitude": "not a number"})
    records = request(caplog, "get", "/report", PARAMS)
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR
    assert records[0].exc_info


def test_unexpected_exception_is_not_logged_by_the_handler(monkeypatch, caplog):
    install_fake(monkeypatch, error=RuntimeError("boom"))
    assert request(caplog, "get", "/report", PARAMS) == []


def test_unexpected_exception_is_reraised_by_the_framework(monkeypatch):
    install_fake(monkeypatch, error=RuntimeError("boom"))
    client = TestClient(app)  # raise_server_exceptions=True by default
    with pytest.raises(RuntimeError):
        client.get("/report", params=PARAMS)


def test_invalid_coordinates_log_nothing(monkeypatch, caplog):
    install_fake(monkeypatch, error=InvalidCoordinatesError("bad"))
    assert request(caplog, "get", "/report", PARAMS) == []


def test_invalid_request_logs_nothing(monkeypatch, caplog):
    install_fake(monkeypatch, result=valid_report())
    assert request(caplog, "get", "/report", {"latitude": "abc"}) == []


def test_not_found_logs_nothing(caplog):
    assert request(caplog, "get", "/nope") == []


def test_method_not_allowed_logs_nothing(caplog):
    assert request(caplog, "post", "/report", PARAMS) == []


def test_report_with_warnings_logs_one_warning(monkeypatch, caplog):
    install_fake(monkeypatch, result=valid_report(["x-warning-text"]))
    records = request(caplog, "get", "/report", PARAMS)
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    assert "x-warning-text" in records[0].getMessage()


def test_clean_report_logs_nothing(monkeypatch, caplog):
    install_fake(monkeypatch, result=valid_report())
    assert request(caplog, "get", "/report", PARAMS) == []
