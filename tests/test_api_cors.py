"""CORS behaviour of the API (deployment-and-finalization, task 2.4).

Hypothesis is not installed in this environment, so the properties are checked
with seeded random cases (fixed seed, reproducible).

Property 2: a blank SILENT_SIGNALS_CORS_ORIGINS disables CORS entirely.
Property 4: the allow-list echo is exact and exclusive.
"""

import random

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.errors import ConfigurationError

CORS_VAR = "SILENT_SIGNALS_CORS_ORIGINS"
SEED = 20240611
CASES = 40

BLANK_VALUES = ["", " ", "   ", "\t", " \t "]
# Non-empty text that normalizes to an empty list is also "no origins".
EMPTY_LIST_VALUES = [",", " , ,", ",,,"]


def _client(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(CORS_VAR, raising=False)
    else:
        monkeypatch.setenv(CORS_VAR, value)
    return TestClient(create_app())


def _cors_headers(response):
    return {k: v for k, v in response.headers.items() if k.startswith("access-control-")}


def _random_origin(rng):
    scheme = rng.choice(["http", "https"])
    label = "".join(rng.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(rng.randint(1, 12)))
    tld = rng.choice(["com", "app", "dev", "io", "org"])
    port = rng.choice(["", "", f":{rng.randint(1, 65535)}"])
    return f"{scheme}://{label}.{tld}{port}"


def _random_allow_list(rng):
    return list(dict.fromkeys(_random_origin(rng) for _ in range(rng.randint(1, 4))))


# --- Property 2 -------------------------------------------------------------

@pytest.mark.parametrize("value", [None] + BLANK_VALUES + EMPTY_LIST_VALUES)
def test_blank_setting_disables_cors(monkeypatch, value):
    """Validates: Requirements 3.2"""
    rng = random.Random(SEED)
    client = _client(monkeypatch, value)
    for _ in range(CASES // 4):
        origin = _random_origin(rng)
        simple = client.get("/health", headers={"Origin": origin})
        assert simple.status_code == 200
        assert _cors_headers(simple) == {}
        preflight = client.options(
            "/health",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )
        assert _cors_headers(preflight) == {}
        # No middleware answers the preflight, so the route rejects OPTIONS.
        assert preflight.status_code == 405


def test_no_cors_middleware_installed_when_blank(monkeypatch):
    """Validates: Requirements 3.2"""
    monkeypatch.delenv(CORS_VAR, raising=False)
    names = [m.cls.__name__ for m in create_app().user_middleware]
    assert "CORSMiddleware" not in names


# --- Property 4 -------------------------------------------------------------

def test_allow_list_echo_is_exact_and_exclusive(monkeypatch):
    """Validates: Requirements 3.6, 3.7"""
    rng = random.Random(SEED + 1)
    for _ in range(CASES):
        allowed = _random_allow_list(rng)
        client = _client(monkeypatch, ",".join(allowed))

        for origin in allowed:
            response = client.get("/health", headers={"Origin": origin})
            assert response.status_code == 200
            assert response.headers["access-control-allow-origin"] == origin

        outsider = _random_origin(rng)
        while outsider in allowed:
            outsider = _random_origin(rng)
        response = client.get("/health", headers={"Origin": outsider})
        assert response.status_code == 200
        assert "access-control-allow-origin" not in response.headers
        assert outsider not in response.headers.values()

        # A request without an Origin header gets no CORS headers at all.
        assert _cors_headers(client.get("/health")) == {}


def test_allow_list_never_uses_wildcard(monkeypatch):
    """Validates: Requirements 3.6"""
    rng = random.Random(SEED + 2)
    for _ in range(CASES):
        allowed = _random_allow_list(rng)
        client = _client(monkeypatch, ",".join(allowed))
        response = client.get("/health", headers={"Origin": rng.choice(allowed)})
        assert response.headers["access-control-allow-origin"] != "*"


def test_trailing_slash_in_setting_still_matches_browser_origin(monkeypatch):
    """Validates: Requirements 3.7"""
    client = _client(monkeypatch, "https://app.example.com/")
    response = client.get("/health", headers={"Origin": "https://app.example.com"})
    assert response.headers["access-control-allow-origin"] == "https://app.example.com"


# --- Example tests ----------------------------------------------------------

ORIGIN = "https://frontend.example.com"


def test_preflight_response_for_allowed_origin(monkeypatch):
    """Validates: Requirements 3.8"""
    client = _client(monkeypatch, ORIGIN)
    response = client.options(
        "/report",
        headers={"Origin": ORIGIN, "Access-Control-Request-Method": "GET"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert "GET" in response.headers["access-control-allow-methods"]


def test_preflight_from_disallowed_origin_is_rejected(monkeypatch):
    """Validates: Requirements 3.7, 3.8"""
    client = _client(monkeypatch, ORIGIN)
    response = client.options(
        "/report",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_allowed_methods_are_get_and_options_only(monkeypatch):
    """Validates: Requirements 3.9"""
    client = _client(monkeypatch, ORIGIN)
    response = client.options(
        "/report",
        headers={"Origin": ORIGIN, "Access-Control-Request-Method": "GET"},
    )
    methods = {m.strip() for m in response.headers["access-control-allow-methods"].split(",")}
    assert methods == {"GET", "OPTIONS"}

    for method in ("POST", "PUT", "DELETE", "PATCH"):
        rejected = client.options(
            "/report",
            headers={"Origin": ORIGIN, "Access-Control-Request-Method": method},
        )
        assert rejected.status_code == 400


def test_credentials_are_not_allowed(monkeypatch):
    """Validates: Requirements 3.9"""
    client = _client(monkeypatch, ORIGIN)
    preflight = client.options(
        "/report",
        headers={"Origin": ORIGIN, "Access-Control-Request-Method": "GET"},
    )
    simple = client.get("/health", headers={"Origin": ORIGIN})
    for response in (preflight, simple):
        assert "access-control-allow-credentials" not in response.headers


def test_cors_headers_are_added_to_error_responses(monkeypatch):
    """Validates: Requirements 3.6"""
    client = _client(monkeypatch, ORIGIN)
    response = client.get("/report", headers={"Origin": ORIGIN})  # missing params
    assert response.status_code == 422
    assert response.headers["access-control-allow-origin"] == ORIGIN


@pytest.mark.parametrize(
    "value",
    ["*", "example.com", "ftp://example.com", "https://example.com/path", "https://example.com?x=1"],
)
def test_invalid_value_stops_startup(monkeypatch, value):
    """Validates: Requirements 3.10"""
    monkeypatch.setenv(CORS_VAR, value)
    app = create_app()  # building the app must not raise
    with pytest.raises(ConfigurationError) as info:
        with TestClient(app):
            pass
    assert CORS_VAR in str(info.value)


def test_valid_value_starts(monkeypatch):
    """Validates: Requirements 3.10"""
    monkeypatch.setenv(CORS_VAR, ORIGIN)
    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 200
