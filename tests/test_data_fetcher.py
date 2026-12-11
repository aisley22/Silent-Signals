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
