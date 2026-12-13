"""Unexpected exceptions never leak their message or type name.

Property 5 of the deployment-and-finalization design.

**Validates: Requirements 4.4**

The repository does not use hypothesis, so the property is checked over 120
deterministic pseudo-random cases (seeded), each with its own exception type
name and message. No network is used.
"""

import random
import string

import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.api import INTERNAL_MESSAGE, app, create_app

CASE_COUNT = 120
EXPECTED_BODY = {
    "error": {"code": "internal_error", "message": "An internal error occurred."}
}

_LETTERS = string.ascii_letters + string.digits


def _token(rng, length):
    return "".join(rng.choice(_LETTERS) for _ in range(length))


def _make_cases():
    rng = random.Random(20240601)
    cases = []
    for index in range(CASE_COUNT):
        # Unique, distinctive strings that cannot occur in the fixed envelope.
        type_name = f"Zq{index}Err{_token(rng, 6)}"
        message = f"zqmsg-{index}-{_token(rng, rng.randint(6, 24))}"
        if index % 3 == 0:
            message += " /srv/app/secret_module.py line 42"
        if index % 5 == 0:
            message += " https://internal.example/path?token=" + _token(rng, 10)
        base = rng.choice([Exception, RuntimeError, ValueError, KeyError, OSError])
        cases.append((type_name, message, base))
    return cases


CASES = _make_cases()


def _exception(type_name, message, base):
    return type(type_name, (base,), {})(message)


def _assert_hidden(response, type_name, message):
    assert response.status_code == 500
    assert response.json() == EXPECTED_BODY
    assert INTERNAL_MESSAGE == "An internal error occurred."
    text = response.text
    assert message not in text
    assert type_name not in text
    # KeyError wraps its message in quotes in str(); check the bare token too.
    assert message.split()[0] not in text


@pytest.mark.parametrize(
    "type_name, message, base", CASES, ids=[f"case{i}" for i in range(len(CASES))]
)
def test_handler_exception_does_not_leak(type_name, message, base):
    exc = _exception(type_name, message, base)
    fresh = create_app()

    @fresh.get("/boom")
    def boom():
        raise exc

    response = TestClient(fresh, raise_server_exceptions=False).get("/boom")
    _assert_hidden(response, type_name, message)


@pytest.mark.parametrize(
    "type_name, message, base", CASES[:20], ids=[f"case{i}" for i in range(20)]
)
def test_pipeline_exception_does_not_leak(monkeypatch, type_name, message, base):
    exc = _exception(type_name, message, base)

    def fake(*args, **kwargs):
        raise exc

    monkeypatch.setattr(pipeline, "get_environment_report", fake)
    response = TestClient(app, raise_server_exceptions=False).get(
        "/report", params={"latitude": 1, "longitude": 2}
    )
    _assert_hidden(response, type_name, message)


def test_case_count_is_at_least_100():
    assert len(CASES) >= 100
    assert len({case[0] for case in CASES}) == len(CASES)
