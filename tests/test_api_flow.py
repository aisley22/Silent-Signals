"""Prove that a request to GET /report runs the REAL pipeline and core.

Only ``requests.get`` is replaced (see tests/http_fakes.py). Everything else
is the real code. "Spies" wrap the real functions: they call through to the
original and just count the calls, so the results are still real.
"""

from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient
from http_fakes import AIR, TIMES, WEATHER, install_fake, make_now

import app.api as api_module
import app.data_fetcher as data_fetcher
import app.environment_engine as environment_engine
import app.pipeline as pipeline_module
import app.recommendations as recommendations
from app.api import app as fastapi_app
from app.constants import AIR_QUALITY_FIELDS, WEATHER_FIELDS
from app.data_processor import normalize_environment_data
from app.environment_engine import analyze_environment
from app.models import EnvironmentReport, ErrorResponse, HourlyAnalysis

LAT, LON = 52.52, 13.41
URL = f"/report?latitude={LAT}&longitude={LON}"
AIR_URL = data_fetcher.AIR_QUALITY_URL
WEATHER_URL = data_fetcher.WEATHER_URL
HTTP_500 = (500, {"error": True, "reason": "x"})

# (module, name) -> the real function, captured when this file is imported.
ORIGINALS = {
    (pipeline_module, "get_environment_report"): pipeline_module.get_environment_report,
    (data_fetcher, "fetch_air_quality"): data_fetcher.fetch_air_quality,
    (data_fetcher, "fetch_weather"): data_fetcher.fetch_weather,
    (pipeline_module, "normalize_environment_data"): pipeline_module.normalize_environment_data,
    (pipeline_module, "analyze_environment"): pipeline_module.analyze_environment,
    (environment_engine, "get_recommendations"): environment_engine.get_recommendations,
    (environment_engine, "classify_aqi"): environment_engine.classify_aqi,
    (recommendations, "classify_aqi"): recommendations.classify_aqi,
}

SPIED_NAMES = [
    "fetch_air_quality",
    "fetch_weather",
    "normalize",
    "analyze",
    "recommend",
    "classify_engine",
    "classify_recs",
]


@pytest.fixture
def client():
    return TestClient(fastapi_app)


def assert_originals_in_place():
    """Every name must still point at the real function."""
    assert api_module.pipeline is pipeline_module
    for (module, name), original in ORIGINALS.items():
        assert getattr(module, name) is original, f"{module.__name__}.{name} was replaced"


def normalized(item):
    """Put an hourly dict through the model so both sides look the same."""
    return HourlyAnalysis.model_validate(item).model_dump()


@pytest.fixture
def flow(monkeypatch):
    """Fake only requests.get, check nothing else is replaced, add spies.

    Returns an object with the FakeGet (``fake``) and the spies. The report
    function is called with a fixed clock so the tests do not depend on time.
    """
    fake = install_fake(monkeypatch)
    assert data_fetcher.requests.get is fake
    assert_originals_in_place()  # identity check BEFORE any request

    class Flow:
        pass

    flow = Flow()
    flow.fake = fake
    flow.report = Mock(wraps=ORIGINALS[(pipeline_module, "get_environment_report")])

    def fixed_clock_report(latitude, longitude):
        return flow.report(latitude, longitude, now=make_now())

    targets = {
        "fetch_air_quality": (data_fetcher, "fetch_air_quality"),
        "fetch_weather": (data_fetcher, "fetch_weather"),
        "normalize": (pipeline_module, "normalize_environment_data"),
        "analyze": (pipeline_module, "analyze_environment"),
        "recommend": (environment_engine, "get_recommendations"),
        "classify_engine": (environment_engine, "classify_aqi"),
        "classify_recs": (recommendations, "classify_aqi"),
    }
    for attr, key in targets.items():
        spy = Mock(wraps=ORIGINALS[key])
        setattr(flow, attr, spy)
        monkeypatch.setattr(key[0], key[1], spy)
    monkeypatch.setattr(pipeline_module, "get_environment_report", fixed_clock_report)
    return flow


def test_real_pipeline_and_core_ran(client, flow):
    response = client.get(URL)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert flow.report.call_count == 1
    assert flow.fetch_air_quality.call_count == 1
    assert flow.fetch_weather.call_count == 1
    assert flow.normalize.call_count == 1
    assert flow.analyze.call_count == len(TIMES) == 24
    assert flow.recommend.call_count == 24
    assert flow.classify_engine.call_count >= 24
    assert flow.classify_recs.call_count >= 24
    assert len(flow.fake.calls) == 2


def test_response_equals_core_output(client, flow):
    response = client.get(URL)
    body = response.json()
    EnvironmentReport.model_validate(body)

    # Computed fresh from the same saved data, with the real functions.
    expected = [
        analyze_environment(r) for r in normalize_environment_data(AIR, WEATHER)
    ]

    assert [normalized(h) for h in body["hourly"]] == [normalized(e) for e in expected]
    assert normalized(body["current"]) == normalized(expected[10])
    assert body["latitude"] == LAT and body["longitude"] == LON
    assert body["warnings"] == []


@pytest.mark.parametrize(
    "query",
    [f"latitude={LAT}&longitude={LON}", "latitude='52.52'&longitude=13.41"],
)
def test_query_values_reach_fetchers_and_upstream(client, flow, query):
    query = query.replace("'", "")
    response = client.get(f"/report?{query}")

    assert response.status_code == 200
    for spy in (flow.fetch_air_quality, flow.fetch_weather):
        (lat, lon), _ = spy.call_args
        assert (lat, lon) == (LAT, LON)
        assert isinstance(lat, float) and isinstance(lon, float)

    by_url = {url: (params, timeout) for url, params, timeout in flow.fake.calls}
    assert set(by_url) == {AIR_URL, WEATHER_URL}
    for url, fields in ((AIR_URL, AIR_QUALITY_FIELDS), (WEATHER_URL, WEATHER_FIELDS)):
        params, timeout = by_url[url]
        assert params["latitude"] == LAT and params["longitude"] == LON
        assert params["forecast_days"] == 1
        assert params["timezone"] == "auto"
        assert list(params["hourly"]) == list(fields)
        assert timeout == 20


def test_plain_real_pipeline_with_real_clock(client, monkeypatch):
    """No clock wrapper: only shape and call counts are checked."""
    fake = install_fake(monkeypatch)
    assert_originals_in_place()
    analyze = Mock(wraps=ORIGINALS[(pipeline_module, "analyze_environment")])
    monkeypatch.setattr(pipeline_module, "analyze_environment", analyze)

    response = client.get(URL)

    assert response.status_code == 200
    body = response.json()
    EnvironmentReport.model_validate(body)
    assert len(body["hourly"]) == len(TIMES)
    assert analyze.call_count == 24
    assert len(fake.calls) == 2
    if body["current"] is None:
        assert any("current hour unavailable" in w for w in body["warnings"])


def fix_clock(monkeypatch):
    """Pass a fixed ``now`` to the real pipeline function (no other change)."""
    original = pipeline_module.get_environment_report

    def wrapper(latitude, longitude, now=None):
        return original(latitude, longitude, now=make_now())

    monkeypatch.setattr(pipeline_module, "get_environment_report", wrapper)


def test_air_quality_timeout_flows_through(client, monkeypatch):
    fix_clock(monkeypatch)
    fake = install_fake(monkeypatch, {AIR_URL: data_fetcher.requests.exceptions.Timeout("slow")})
    response = client.get(URL)

    assert response.status_code == 200
    body = response.json()
    EnvironmentReport.model_validate(body)
    assert body["warnings"] == ["air_quality unavailable: FetchTimeoutError"]
    assert all(h["aqi"] is None for h in body["hourly"])
    assert len(fake.calls) == 2


def test_weather_http_error_flows_through(client, monkeypatch):
    fix_clock(monkeypatch)
    install_fake(monkeypatch, {WEATHER_URL: HTTP_500})
    response = client.get(URL)

    assert response.status_code == 200
    body = response.json()
    EnvironmentReport.model_validate(body)
    assert body["warnings"] == ["weather unavailable: FetchHTTPError"]
    assert all(h["temperature"] is None for h in body["hourly"])


def test_both_timeouts_give_504(client, monkeypatch):
    fake = install_fake(monkeypatch, {
        AIR_URL: data_fetcher.requests.exceptions.Timeout("slow"),
        WEATHER_URL: data_fetcher.requests.exceptions.Timeout("slow"),
    })
    response = client.get(URL)

    assert response.status_code == 504
    body = response.json()
    ErrorResponse.model_validate(body)
    assert body["error"]["code"] == "upstream_timeout"
    assert len(fake.calls) == 2


def test_both_http_errors_give_502(client, monkeypatch):
    fake = install_fake(monkeypatch, {AIR_URL: HTTP_500, WEATHER_URL: HTTP_500})
    response = client.get(URL)

    assert response.status_code == 502
    body = response.json()
    ErrorResponse.model_validate(body)
    assert body["error"]["code"] == "upstream_unavailable"
    assert len(fake.calls) == 2


def test_invalid_coordinates_stop_before_fetching(client, flow):
    response = client.get("/report?latitude=95&longitude=0")

    assert response.status_code == 422
    body = response.json()
    ErrorResponse.model_validate(body)
    assert body["error"]["code"] == "invalid_coordinates"
    assert flow.report.call_count == 1  # the real pipeline did run
    assert flow.fetch_air_quality.call_count == 0
    assert flow.fetch_weather.call_count == 0
    assert flow.fake.calls == []


def test_invalid_setting_gives_500_without_fetching(client, monkeypatch):
    fake = install_fake(monkeypatch)
    monkeypatch.setenv("SILENT_SIGNALS_TIMEOUT_SECONDS", "abc")
    response = client.get(URL)

    assert response.status_code == 500
    body = response.json()
    ErrorResponse.model_validate(body)
    assert body["error"]["code"] == "configuration_error"
    assert fake.calls == []
