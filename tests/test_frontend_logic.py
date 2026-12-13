"""Logic tests for frontend/app.js, run through Node with a fake DOM.

Covers design Properties 6 (invalid coordinates never reach the network),
7 (successful rendering is complete), 8 (error display matches the envelope)
and trailing-slash handling of the API base URL.
"""
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node executable not found on PATH")

HARNESS = Path(__file__).parent / "frontend_logic_harness.js"
UNREACHABLE = "The service could not be reached. Please try again later."


def run(scenario):
    proc = subprocess.run(
        [NODE, str(HARNESS)], input=json.dumps(scenario),
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def all_text(node):
    out = [node["text"]] if node["text"] else []
    for c in node["children"]:
        out.extend(all_text(c))
    return out


def find(node, tag):
    found = [node] if node["tag"] == tag else []
    for c in node["children"]:
        found.extend(find(c, tag))
    return found


def make_report(n_hours=3, warnings=("Stale data",), current=True):
    hourly = [
        {"time": f"2025-01-01T{h:02d}:00", "aqi": 40 + h, "aqi_category": "Good",
         "temperature": 10.5 + h, "uv_index": 1.5, "recommendations": [f"rec-{h}-a", f"rec-{h}-b"]}
        for h in range(n_hours)
    ]
    return {
        "latitude": 52.52, "longitude": 13.41,
        "current": dict(hourly[0]) if current and hourly else None,
        "hourly": hourly, "warnings": list(warnings),
    }


# ---- Property 6: invalid coordinates never reach the network ----

INVALID_PAIRS = [
    ("", "13"), ("52", ""), ("abc", "13"), ("52", "xyz"), ("91", "0"), ("-90.5", "0"),
    ("0", "180.1"), ("0", "-181"), ("1e2", "0"), ("NaN", "0"), ("Infinity", "0"),
    ("0x10", "0"), ("1,5", "0"), ("--1", "0"), ("   ", "   "),
]


@pytest.mark.parametrize("lat,lon", INVALID_PAIRS)
def test_invalid_coordinates_make_no_request(lat, lon):
    out = run({"lat": lat, "lon": lon, "response": {"status": 200, "body": make_report()}})
    assert out["fetchCalls"] == []
    assert out["prevented"] is True
    errs = find(out["results"], "p")
    assert len(errs) == 1 and errs[0]["className"] == "error"
    assert errs[0]["text"]


@pytest.mark.parametrize("lat", [random.Random(1).uniform(90.001, 1e6) * s for s in (1, -1)] + [random.Random(2).uniform(90.001, 1e3) * s for s in (1, -1)])
def test_out_of_range_latitude_property(lat):
    out = run({"lat": repr(lat), "lon": "0", "response": {"status": 200, "body": make_report()}})
    assert out["fetchCalls"] == []


# ---- Property 7: successful rendering is complete ----

def test_successful_render_shows_all_report_data():
    report = make_report(n_hours=3)
    out = run({"lat": "52.52", "lon": "13.41", "response": {"status": 200, "body": report}})
    assert len(out["fetchCalls"]) == 1
    assert out["submitDisabled"] is False
    texts = " | ".join(all_text(out["results"]))
    assert "Current conditions" in texts and "Recommendations" in texts
    assert len(find(out["results"], "tr")) == 1 + 3  # header + hourly rows
    for h in report["hourly"]:
        for rec in h["recommendations"]:
            assert rec in texts
        assert h["time"] in texts
    assert "Stale data" in texts
    assert not [n for n in find(out["results"], "p") if n["className"] == "error"]


def test_successful_render_empty_hourly_and_null_current():
    report = make_report(n_hours=0, warnings=[], current=False)
    out = run({"lat": "0", "lon": "0", "response": {"status": 200, "body": report}})
    texts = " | ".join(all_text(out["results"]))
    assert "No current-hour data is available." in texts
    assert "No hourly data is available." in texts


def test_html_in_api_values_is_inserted_as_text():
    report = make_report(n_hours=1, warnings=["<img src=x onerror=alert(1)>"])
    out = run({"lat": "0", "lon": "0", "response": {"status": 200, "body": report}})
    assert "<img src=x onerror=alert(1)>" in all_text(out["results"])
    assert find(out["results"], "img") == []


@pytest.mark.parametrize("n", [0, 1, 7, 30])
def test_one_row_per_hour_property(n):
    out = run({"lat": "1", "lon": "2", "response": {"status": 200, "body": make_report(n_hours=n)}})
    rows = find(out["results"], "tr")
    assert len(rows) == (n + 1 if n else 0)


# ---- Property 8: error display matches the envelope, never the raw body ----

def test_error_envelope_message_is_displayed():
    body = {"error": {"code": "UPSTREAM_ERROR", "message": "Weather provider failed."}, "trace": "SECRET"}
    out = run({"lat": "1", "lon": "2", "response": {"status": 502, "body": body}})
    texts = all_text(out["results"])
    assert texts == ["Weather provider failed."]
    assert out["submitDisabled"] is False


@pytest.mark.parametrize("response", [
    {"status": 500, "rawText": "<html>Internal Server Error stacktrace</html>"},
    {"status": 500, "body": {"detail": "raw secret detail"}},
    {"status": 502, "body": {"error": {"message": ""}}},
    {"status": 200, "body": {"unexpected": True}},
    {"throws": True},
])
def test_non_envelope_or_network_failure_shows_generic_message(response):
    out = run({"lat": "1", "lon": "2", "response": response})
    assert all_text(out["results"]) == [UNREACHABLE]
    assert out["submitDisabled"] is False


@pytest.mark.parametrize("msg", ["x", "Bad <b>input</b> & more", "line one", "\u00e9\u4e2d\u6587 message"])
@pytest.mark.parametrize("status", [400, 422, 502])
def test_envelope_message_property(msg, status):
    body = {"error": {"code": "X", "message": msg}, "secret": "RAW-BODY-LEAK"}
    out = run({"lat": "1", "lon": "2", "response": {"status": status, "body": body}})
    assert all_text(out["results"]) == [msg]


# ---- Trailing-slash handling ----

@pytest.mark.parametrize("base,expected_prefix", [
    ("https://api.example.com", "https://api.example.com/report?"),
    ("https://api.example.com/", "https://api.example.com/report?"),
    ("https://api.example.com///", "https://api.example.com/report?"),
    ("", "/report?"),
])
def test_base_url_trailing_slashes_normalised(base, expected_prefix):
    out = run({"base": base, "lat": "52.52", "lon": "13.41",
               "response": {"status": 200, "body": make_report()}})
    assert out["fetchCalls"] == [expected_prefix + "latitude=52.52&longitude=13.41"]
    assert "//report" not in out["fetchCalls"][0].replace("https://", "")
