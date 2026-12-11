"""Shared fake-HTTP helpers for tests.

This is a plain helper module, not a test file (pytest does not collect it).
Only ``requests.get`` is replaced. It returns real, saved Open-Meteo
responses from tests/fixtures. Everything else in the app runs for real.

Import it from a test file with: ``from http_fakes import install_fake``
(pytest puts the tests/ folder on sys.path, so this works).
"""

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from app import data_fetcher

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name):
    """Read a saved JSON response from tests/fixtures."""
    with open(FIXTURES / name, encoding="utf-8") as f:
        return json.load(f)


AIR = load_fixture("air_quality_response.json")
WEATHER = load_fixture("weather_response.json")
TIMES = AIR["hourly"]["time"]


def make_now(index=10):
    """A UTC time inside the fixture hour at ``index`` (no fixed date)."""
    local = datetime.fromisoformat(TIMES[index])
    offset = WEATHER["utc_offset_seconds"]
    utc = (local - timedelta(seconds=offset)).replace(tzinfo=timezone.utc)
    return utc + timedelta(minutes=30)


class FakeResponse:
    """Looks like the small part of requests.Response that the app uses."""

    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = body

    def raise_for_status(self):
        # Like the real thing: error statuses (400 and up) raise.
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        # A deep copy, so one test cannot change the shared fixture data.
        return copy.deepcopy(self._body)


class FakeGet:
    """Stand-in for requests.get. Records calls; supports overrides.

    overrides maps a URL to an Exception (raised), or to a
    (status_code, body) tuple, or to a plain body (returned with 200).
    URLs without an override get the air-quality or weather fixture.
    """

    def __init__(self, overrides=None):
        self.calls = []  # list of (url, params, timeout)
        self.overrides = overrides or {}

    def __call__(self, url, params=None, timeout=None, **kwargs):
        self.calls.append((url, params, timeout))
        if url in self.overrides:
            override = self.overrides[url]
            if isinstance(override, Exception):
                raise override
            if isinstance(override, tuple):
                return FakeResponse(*override)
            return FakeResponse(200, override)
        body = AIR if url == data_fetcher.AIR_QUALITY_URL else WEATHER
        return FakeResponse(200, body)


def install_fake(monkeypatch, overrides=None):
    """Replace requests.get with a FakeGet for this test and return it."""
    fake = FakeGet(overrides)
    monkeypatch.setattr(data_fetcher.requests, "get", fake)
    return fake
