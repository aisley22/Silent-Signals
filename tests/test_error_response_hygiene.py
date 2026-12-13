"""Error bodies must not leak internals (deployment requirement 9.4).

For an unknown path, a wrong method, an invalid coordinate and an unexpected
exception, the body must contain no stack trace, file path, exception class
name or upstream URL. No network is used.
"""

import re

import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.api import app

SECRET_URL = "https://api.open-meteo.com/v1/forecast?secret=1"
SECRET_PATH = r"C:\secret\app\pipeline.py"


class LeakyInternalError(RuntimeError):
    pass


def client():
    return TestClient(app, raise_server_exceptions=False)


def assert_clean(response, extra_forbidden=()):
    text = response.text
    assert "Traceback" not in text
    assert 'File "' not in text
    assert not re.search(r"https?://", text)
    assert "open-meteo" not in text.lower()
    assert not re.search(r"[A-Za-z]:\\", text)
    assert not re.search(r"\.py\b", text)
    assert not re.search(r"\b\w+(Error|Exception)\b", text)
    for item in extra_forbidden:
        assert item not in text


def test_unknown_path_is_clean():
    response = client().get("/no/such/path")
    assert response.status_code == 404
    assert_clean(response)


def test_wrong_method_is_clean():
    response = client().post("/report", params={"latitude": 1, "longitude": 2})
    assert response.status_code == 405
    assert_clean(response)


@pytest.mark.parametrize("params", [{"latitude": 95, "longitude": 2},
                                    {"latitude": "abc", "longitude": 2}])
def test_invalid_coordinate_is_clean(params):
    response = client().get("/report", params=params)
    assert response.status_code == 422
    assert_clean(response)


def test_unexpected_exception_is_clean(monkeypatch):
    def boom(*args, **kwargs):
        raise LeakyInternalError(f"failed at {SECRET_PATH} calling {SECRET_URL}")

    monkeypatch.setattr(pipeline, "get_environment_report", boom)
    response = client().get("/report", params={"latitude": 1, "longitude": 2})
    assert response.status_code == 500
    assert_clean(response, extra_forbidden=("LeakyInternalError", "secret"))
