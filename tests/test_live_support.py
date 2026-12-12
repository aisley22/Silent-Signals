"""Offline tests of tests/live_support.py (fake real_get, no network)."""

import copy

import pytest
import requests
from http_fakes import AIR, WEATHER

import live_support
from app.constants import AIR_QUALITY_FIELDS, WEATHER_FIELDS
from live_support import (
    LIVE_BUDGET, Call, LiveBudgetExceeded, RecordingGet, Verdict,
    apply_verdict, classify_call, classify_run, structure_problems,
)

EXC = requests.exceptions


@pytest.fixture(autouse=True)
def fresh_budget():
    before = live_support.calls_made()
    live_support.reset_budget()
    yield
    live_support.reset_budget(before)


def call(**kw):
    return Call("http://x", {}, 1, **kw)


@pytest.mark.parametrize("exc", [
    EXC.ConnectionError("x"), EXC.ConnectTimeout("x"),
    EXC.ReadTimeout("x"), EXC.Timeout("x"),
])
def test_connection_and_timeout_are_infrastructure(exc):
    assert classify_call(call(exception=exc))[0] == "infrastructure"


@pytest.mark.parametrize("exc", [
    EXC.SSLError("x"), ValueError("x"), RuntimeError("x"),
])
def test_ssl_and_other_exceptions_are_application(exc):
    assert classify_call(call(exception=exc))[0] == "application"


def test_429_reason_text():
    assert classify_call(call(status=429, body={})) == (
        "infrastructure", "rate limited by Open-Meteo (HTTP 429)")


@pytest.mark.parametrize("status", [502, 503, 504])
def test_gateway_statuses_are_infrastructure(status):
    kind, reason = classify_call(call(status=status, body={}))
    assert kind == "infrastructure"
    assert f"HTTP {status}" in reason


@pytest.mark.parametrize("status", [400, 401, 404, 500])
def test_other_error_statuses_are_application(status):
    kind, reason = classify_call(call(status=status, body={}))
    assert kind == "application"
    assert f"HTTP {status}" in reason


def test_non_json_success_is_application():
    assert classify_call(call(status=200, body_is_json=False))[0] == "application"


def test_good_call_is_ok():
    assert classify_call(call(status=200, body={}))[0] == "ok"


GOOD = call(status=200, body={})
APP = call(status=400, body={})
INFRA = call(status=503, body={})


def test_application_beats_infrastructure():
    verdict = classify_run([INFRA, APP])
    assert verdict.kind == "fail"
    assert verdict.message.startswith("APPLICATION FAILURE: ")
    assert "HTTP 400" in verdict.message


def test_infrastructure_only_skips():
    verdict = classify_run([GOOD, INFRA])
    assert verdict.kind == "skip"
    assert verdict.message.startswith("INFRASTRUCTURE FAILURE: ")


def test_api_error_with_good_calls_fails():
    verdict = classify_run([GOOD, GOOD], api_status=500)
    assert verdict.kind == "fail"
    assert verdict.message == (
        "APPLICATION FAILURE: API returned HTTP 500 although the upstream calls succeeded")


def test_all_good_is_ok():
    assert classify_run([GOOD, GOOD], api_status=200).kind == "ok"
    assert classify_run([GOOD]).kind == "ok"


def test_apply_verdict_outcomes():
    with pytest.raises(pytest.skip.Exception, match="INFRASTRUCTURE"):
        apply_verdict(Verdict("skip", "INFRASTRUCTURE FAILURE: x"))
    with pytest.raises(pytest.fail.Exception, match="APPLICATION"):
        apply_verdict(Verdict("fail", "APPLICATION FAILURE: x"))
    assert apply_verdict(Verdict("ok")) is None


class FakeReal:
    def __init__(self, outcome=None):
        self.count = 0
        self.outcome = outcome

    def __call__(self, url, params=None, timeout=None, **kw):
        self.count += 1
        if isinstance(self.outcome, Exception):
            raise self.outcome

        class R:
            status_code = 200

            def json(self):
                return {"a": 1}
        return R()


def test_no_retry_after_failure():
    real = FakeReal(EXC.ConnectionError("down"))
    rec = RecordingGet(real)
    with pytest.raises(EXC.ConnectionError):
        rec("http://x", params={}, timeout=1)
    assert real.count == 1
    assert rec.calls[0].exception is real.outcome


def test_records_status_and_body():
    rec = RecordingGet(FakeReal())
    rec("http://x", params={"p": 1}, timeout=5)
    c = rec.calls[0]
    assert (c.status, c.body, c.body_is_json, c.timeout) == (200, {"a": 1}, True, 5)


def test_invalid_json_body_is_recorded():
    class Bad:
        status_code = 200

        def json(self):
            raise ValueError("no json")
    rec = RecordingGet(lambda *a, **k: Bad())
    rec("http://x")
    assert rec.calls[0].body_is_json is False and rec.calls[0].body is None


def test_budget_refuses_fifth_call():
    real = FakeReal()
    rec = RecordingGet(real)
    for _ in range(LIVE_BUDGET):
        rec("http://x")
    with pytest.raises(LiveBudgetExceeded):
        rec("http://x")
    assert real.count == LIVE_BUDGET
    assert live_support.calls_made() == LIVE_BUDGET


AIR_FIELDS = list(AIR_QUALITY_FIELDS)
WEATHER_LIST = list(WEATHER_FIELDS)


@pytest.mark.parametrize("fixture, fields", [(AIR, AIR_FIELDS), (WEATHER, WEATHER_LIST)])
def test_fixture_matches_itself(fixture, fields):
    assert structure_problems(copy.deepcopy(fixture), fixture, fields) == []


def damaged(mutate):
    body = copy.deepcopy(AIR)
    mutate(body)
    return structure_problems(body, AIR, AIR_FIELDS)


def _set(key, value):
    return lambda b: b.__setitem__(key, value)


@pytest.mark.parametrize("mutate, expected", [
    (lambda b: b.pop("timezone"), "missing top-level key: timezone"),
    (lambda b: b["hourly"].pop("pm10"), "pm10"),
    (lambda b: b["hourly"].__setitem__("pm10", b["hourly"]["pm10"][:5]), "pm10 has 5"),
    (lambda b: b["hourly_units"].__setitem__("pm10", "ppm"), "unit changed for pm10"),
    (_set("utc_offset_seconds", 3600.0), "utc_offset_seconds"),
    (_set("utc_offset_seconds", True), "utc_offset_seconds"),
    (lambda b: b["hourly"].__setitem__("time", b["hourly"]["time"][:23]), "expected 24"),
    (lambda b: b["hourly"]["time"].__setitem__(0, "2026-12-11 00:00"), "bad time string"),
])
def test_damaged_bodies_report_problems(mutate, expected):
    problems = damaged(mutate)
    assert any(expected in p for p in problems), problems


def test_two_forecast_days_expect_48_entries():
    problems = structure_problems(copy.deepcopy(AIR), AIR, AIR_FIELDS, forecast_days=2)
    assert any("expected 48" in p for p in problems)
