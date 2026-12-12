"""Helpers for the opt-in live tests (RUN_LIVE_TESTS=1).

Nothing here runs by itself. Ordinary tests only exercise these helpers with
fake functions. ``RecordingGet`` is the only code that can reach the network,
and it refuses to make more than LIVE_BUDGET upstream calls per session.
"""

import re
from dataclasses import dataclass
from typing import Any, Optional

import pytest
import requests

LIVE_BUDGET = 4
INFRASTRUCTURE_STATUSES = {429, 502, 503, 504}

_calls_made = 0


class LiveBudgetExceeded(RuntimeError):
    """Raised before a call that would go over LIVE_BUDGET."""


def reset_budget(value=0):
    """Set the session counter (used by tests of this module)."""
    global _calls_made
    _calls_made = value


def calls_made():
    """Number of upstream calls made so far in this session."""
    return _calls_made


@dataclass
class Call:
    """One recorded upstream call."""

    url: str
    params: Any
    timeout: Any
    status: Optional[int] = None
    body: Any = None
    exception: Optional[BaseException] = None
    body_is_json: bool = True


class RecordingGet:
    """Replacement for requests.get that records calls and enforces the budget."""

    def __init__(self, real_get=None):
        self.real_get = real_get if real_get is not None else requests.get
        self.calls = []

    def __call__(self, url, params=None, timeout=None, **kwargs):
        global _calls_made
        if _calls_made >= LIVE_BUDGET:
            raise LiveBudgetExceeded(
                f"Live budget of {LIVE_BUDGET} upstream calls is used up; "
                "refusing to call again"
            )
        _calls_made += 1
        try:
            response = self.real_get(url, params=params, timeout=timeout, **kwargs)
        except requests.exceptions.RequestException as exc:
            self.calls.append(Call(url, params, timeout, exception=exc))
            raise
        try:
            body, is_json = response.json(), True
        except ValueError:
            body, is_json = None, False
        self.calls.append(
            Call(url, params, timeout, status=response.status_code,
                 body=body, body_is_json=is_json)
        )
        return response


def classify_call(call):
    """Return (kind, reason); kind is "ok", "infrastructure" or "application"."""
    exc = call.exception
    if exc is not None:
        name = type(exc).__name__
        if isinstance(exc, requests.exceptions.SSLError):
            return "application", f"SSL error ({name}): {exc}"
        if isinstance(exc, (requests.exceptions.ConnectionError,
                            requests.exceptions.Timeout)):
            return "infrastructure", f"{name}: {exc}"
        return "application", f"unexpected {name}: {exc}"
    status = call.status
    if status == 429:
        return "infrastructure", "rate limited by Open-Meteo (HTTP 429)"
    if status in INFRASTRUCTURE_STATUSES:
        return "infrastructure", f"HTTP {status} from Open-Meteo"
    if status is not None and status >= 400:
        return "application", f"HTTP {status} from Open-Meteo"
    if not call.body_is_json:
        return "application", f"HTTP {status} body is not valid JSON"
    return "ok", "ok"


@dataclass
class Verdict:
    kind: str  # "ok", "skip" or "fail"
    message: str = ""


def classify_run(calls, api_status=None):
    """Decide the outcome of a live run. Application failures win."""
    results = [(call.url, *classify_call(call)) for call in calls]
    app = [f"{url}: {why}" for url, kind, why in results if kind == "application"]
    infra = [f"{url}: {why}" for url, kind, why in results if kind == "infrastructure"]
    if app:
        return Verdict("fail", "APPLICATION FAILURE: " + "; ".join(app))
    if infra:
        return Verdict("skip", "INFRASTRUCTURE FAILURE: " + "; ".join(infra))
    if api_status is not None and api_status != 200:
        return Verdict(
            "fail",
            f"APPLICATION FAILURE: API returned HTTP {api_status} "
            "although the upstream calls succeeded",
        )
    return Verdict("ok")


def apply_verdict(verdict):
    """Skip or fail the current test as the verdict says; return None if ok."""
    if verdict.kind == "skip":
        pytest.skip(verdict.message)
    if verdict.kind == "fail":
        pytest.fail(verdict.message, pytrace=False)
    return None


_TIME_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")


def structure_problems(live_body, fixture_body, fields, forecast_days=1):
    """Compare a live response with a saved fixture; return readable problems."""
    problems = []
    if not isinstance(live_body, dict):
        return ["response body is not a JSON object"]
    for key in fixture_body:
        if key not in live_body:
            problems.append(f"missing top-level key: {key}")

    offset = live_body.get("utc_offset_seconds")
    if not isinstance(offset, int) or isinstance(offset, bool):
        problems.append(f"utc_offset_seconds is not an int: {offset!r}")

    hourly = live_body.get("hourly")
    if not isinstance(hourly, dict):
        problems.append("hourly is missing or not an object")
        hourly = {}
    times = hourly.get("time")
    if not isinstance(times, list):
        problems.append("hourly.time is missing or not a list")
        times = []
    else:
        if len(times) != 24 * forecast_days:
            problems.append(
                f"hourly.time has {len(times)} entries, expected {24 * forecast_days}"
            )
        bad = [t for t in times if not (isinstance(t, str) and _TIME_PATTERN.match(t))]
        if bad:
            problems.append(f"bad time string: {bad[0]!r}")
    for field in fields:
        values = hourly.get(field)
        if not isinstance(values, list):
            problems.append(f"hourly.{field} is missing or not a list")
        elif len(values) != len(times):
            problems.append(
                f"hourly.{field} has {len(values)} values, hourly.time has {len(times)}"
            )

    live_units = live_body.get("hourly_units")
    fixture_units = fixture_body.get("hourly_units", {})
    if not isinstance(live_units, dict):
        problems.append("hourly_units is missing or not an object")
        live_units = {}
    for name in ["time", *fields]:
        if live_units.get(name) != fixture_units.get(name):
            problems.append(
                f"unit changed for {name}: {live_units.get(name)!r} "
                f"instead of {fixture_units.get(name)!r}"
            )
    return problems
