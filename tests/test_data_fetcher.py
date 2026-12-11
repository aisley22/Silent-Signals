import pytest
import requests

from app import data_fetcher
from app.constants import AIR_QUALITY_FIELDS, WEATHER_FIELDS
from app.errors import (
    DataFetchError,
    FetchHTTPError,
    FetchTimeoutError,
    InvalidCoordinatesError,
    MalformedResponseError,
)


class FakeResponse:
    def __init__(self, payload=None, status_code=200, json_error=None):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        if self._json_error is not None:
            raise self._json_error
        return self._payload


class FakeGet:
    """Records calls to requests.get and returns/raises a canned outcome."""

    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def install(monkeypatch, outcome):
    fake = FakeGet(outcome)
    monkeypatch.setattr(data_fetcher.requests, "get", fake)
    return fake


CASES = [
    (data_fetcher.fetch_air_quality, data_fetcher.AIR_QUALITY_URL, AIR_QUALITY_FIELDS),
    (data_fetcher.fetch_weather, data_fetcher.WEATHER_URL, WEATHER_FIELDS),
]
fetchers = pytest.mark.parametrize("fetch,url,fields", CASES)
only_fetch = pytest.mark.parametrize("fetch", [c[0] for c in CASES])


@fetchers
def test_success_returns_json_and_uses_expected_request(monkeypatch, fetch, url, fields):
    payload = {"hourly": {"time": ["2024-01-01T00:00"]}, "utc_offset_seconds": 0}
    fake = install(monkeypatch, FakeResponse(payload))

    result = fetch("10", 20)

    assert result is payload
    assert result == {"hourly": {"time": ["2024-01-01T00:00"]}, "utc_offset_seconds": 0}
    assert len(fake.calls) == 1
    called_url, kwargs = fake.calls[0]
    assert called_url == url
    assert kwargs["timeout"] == 20
    params = kwargs["params"]
    assert params["hourly"] == list(fields)
    assert params["latitude"] == 10.0 and isinstance(params["latitude"], float)
    assert params["longitude"] == 20.0 and isinstance(params["longitude"], float)


@fetchers
def test_constants_not_mutated(monkeypatch, fetch, url, fields):
    snapshot = list(fields)
    fake = install(monkeypatch, FakeResponse({"hourly": {}}))

    fetch(1, 2)

    params = fake.calls[0][1]["params"]
    assert params["hourly"] is not fields
    params["hourly"].append("extra")
    assert list(fields) == snapshot


@only_fetch
@pytest.mark.parametrize("status", [404, 500])
def test_http_error(monkeypatch, fetch, status):
    install(monkeypatch, FakeResponse({}, status_code=status))

    with pytest.raises(FetchHTTPError) as info:
        fetch(1, 2)

    assert info.value.status_code == status
    assert isinstance(info.value.__cause__, requests.exceptions.HTTPError)


@only_fetch
def test_timeout(monkeypatch, fetch):
    original = requests.exceptions.Timeout("slow")
    install(monkeypatch, original)

    with pytest.raises(FetchTimeoutError) as info:
        fetch(1, 2)

    assert info.value.__cause__ is original


@only_fetch
def test_connection_error(monkeypatch, fetch):
    original = requests.exceptions.ConnectionError("down")
    install(monkeypatch, original)

    with pytest.raises(DataFetchError) as info:
        fetch(1, 2)

    assert not isinstance(info.value, (FetchTimeoutError, FetchHTTPError))
    assert info.value.__cause__ is original


@only_fetch
def test_invalid_json(monkeypatch, fetch):
    original = ValueError("bad json")
    install(monkeypatch, FakeResponse(json_error=original))

    with pytest.raises(MalformedResponseError) as info:
        fetch(1, 2)

    assert info.value.__cause__ is original


@only_fetch
@pytest.mark.parametrize(
    "payload",
    [[1, 2], {"other": 1}, {"hourly": None}, {"hourly": [1]}, {"hourly": "x"}],
)
def test_malformed_structure(monkeypatch, fetch, payload):
    install(monkeypatch, FakeResponse(payload))

    with pytest.raises(MalformedResponseError):
        fetch(1, 2)


@only_fetch
@pytest.mark.parametrize(
    "lat,lon",
    [(95, 0), (0, 200), (None, 0), (0, None), ("abc", 0), (0, "abc"), (True, 0), (0, True)],
)
def test_invalid_coordinates_make_no_request(monkeypatch, fetch, lat, lon):
    fake = install(monkeypatch, FakeResponse({"hourly": {}}))

    with pytest.raises(InvalidCoordinatesError):
        fetch(lat, lon)

    assert fake.calls == []


# ---------------------------------------------------------------------------
# Task 4.2: error reasons, settings overrides, defaults, config errors
# ---------------------------------------------------------------------------

from app.errors import ConfigurationError  # noqa: E402

URL_VARS = {
    data_fetcher.fetch_air_quality: "SILENT_SIGNALS_AIR_QUALITY_URL",
    data_fetcher.fetch_weather: "SILENT_SIGNALS_WEATHER_URL",
}


@only_fetch
def test_http_error_includes_reason(monkeypatch, fetch):
    reason = "Cannot initialize WeatherVariable from invalid String value foo."
    fake = install(
        monkeypatch,
        FakeResponse({"error": True, "reason": reason}, status_code=400),
    )

    with pytest.raises(FetchHTTPError) as info:
        fetch(1, 2)

    err = info.value
    url = fake.calls[0][0]
    assert err.reason == reason
    assert err.status_code == 400
    assert str(err).endswith(f": {reason}")
    assert "400" in str(err) and url in str(err)
    assert isinstance(err.__cause__, requests.exceptions.HTTPError)


@only_fetch
def test_http_error_reason_truncated_to_200(monkeypatch, fetch):
    install(
        monkeypatch,
        FakeResponse({"reason": "x" * 500}, status_code=400),
    )

    with pytest.raises(FetchHTTPError) as info:
        fetch(1, 2)

    assert info.value.reason == "x" * 200


@only_fetch
@pytest.mark.parametrize(
    "payload",
    [{}, [1, 2], "oops", {"reason": 5}, {"reason": None}],
)
def test_http_error_without_usable_reason(monkeypatch, fetch, payload):
    fake = install(monkeypatch, FakeResponse(payload, status_code=500))

    with pytest.raises(FetchHTTPError) as info:
        fetch(1, 2)

    assert info.value.reason is None
    assert info.value.status_code == 500
    assert str(info.value) == (
        f"Request to {fake.calls[0][0]} failed with HTTP status 500"
    )


@only_fetch
def test_http_error_non_json_body(monkeypatch, fetch):
    fake = install(
        monkeypatch,
        FakeResponse(status_code=502, json_error=ValueError("not json")),
    )

    with pytest.raises(FetchHTTPError) as info:
        fetch(1, 2)

    assert info.value.reason is None
    assert str(info.value) == (
        f"Request to {fake.calls[0][0]} failed with HTTP status 502"
    )


@only_fetch
def test_url_override_applies_only_to_its_endpoint(monkeypatch, fetch):
    monkeypatch.setenv(URL_VARS[fetch], "http://example.test/custom")
    fake = install(monkeypatch, FakeResponse({"hourly": {}}))

    fetch(1, 2)

    assert fake.calls[0][0] == "http://example.test/custom"


def test_url_override_leaves_other_endpoint_unaffected(monkeypatch):
    monkeypatch.setenv("SILENT_SIGNALS_AIR_QUALITY_URL", "https://aq.test/x")
    fake = install(monkeypatch, FakeResponse({"hourly": {}}))

    data_fetcher.fetch_air_quality(1, 2)
    data_fetcher.fetch_weather(1, 2)

    assert fake.calls[0][0] == "https://aq.test/x"
    assert fake.calls[1][0] == data_fetcher.WEATHER_URL


@only_fetch
def test_timeout_and_forecast_days_overrides(monkeypatch, fetch):
    monkeypatch.setenv("SILENT_SIGNALS_TIMEOUT_SECONDS", "5")
    monkeypatch.setenv("SILENT_SIGNALS_FORECAST_DAYS", "3")
    fake = install(monkeypatch, FakeResponse({"hourly": {}}))

    fetch(1, 2)

    kwargs = fake.calls[0][1]
    assert kwargs["timeout"] == 5
    assert kwargs["params"]["forecast_days"] == 3


@fetchers
def test_defaults_without_env(monkeypatch, fetch, url, fields):
    fake = install(monkeypatch, FakeResponse({"hourly": {}}))

    fetch(1, 2)

    called_url, kwargs = fake.calls[0]
    assert called_url == url
    assert kwargs["timeout"] == 20
    assert kwargs["params"]["forecast_days"] == 1
    assert kwargs["params"]["timezone"] == "auto"


BAD_ENV = [
    ("SILENT_SIGNALS_TIMEOUT_SECONDS", "abc"),
    ("SILENT_SIGNALS_FORECAST_DAYS", "9"),
    ("SILENT_SIGNALS_AIR_QUALITY_URL", "ftp://x"),
    ("SILENT_SIGNALS_WEATHER_URL", "ftp://x"),
]


@only_fetch
@pytest.mark.parametrize("var,value", BAD_ENV)
def test_invalid_config_raises_without_request(monkeypatch, fetch, var, value):
    monkeypatch.setenv(var, value)
    fake = install(monkeypatch, FakeResponse({"hourly": {}}))
    try:
        fetch(1, 2)
    except ConfigurationError as exc:
        assert not isinstance(exc, DataFetchError)
    else:
        # Only the endpoint-specific URL variable may be ignored by the other fetcher.
        assert var in URL_VARS.values() and var != URL_VARS[fetch]
        return
    assert fake.calls == []


@only_fetch
def test_coordinates_validated_before_settings(monkeypatch, fetch):
    monkeypatch.setenv("SILENT_SIGNALS_TIMEOUT_SECONDS", "abc")
    fake = install(monkeypatch, FakeResponse({"hourly": {}}))

    with pytest.raises(InvalidCoordinatesError):
        fetch(95, 0)

    assert fake.calls == []
