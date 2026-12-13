"""Pure-function tests for frontend/app.js, run through tests/dashboard_harness.js.

Feature: frontend-dashboard-polish. Seeded random.Random is used instead of
hypothesis. Each property batches all its cases into one node process.
"""
import json
import math
import random
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

HARNESS = Path(__file__).resolve().parent / "dashboard_harness.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def _run(payload):
    proc = subprocess.run(
        [NODE, str(HARNESS)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def call_many(calls):
    out = _run({"mode": "pure", "calls": [{"fn": f, "args": a} for f, a in calls]})
    results = out["results"]
    for r in results:
        assert "error" not in r, r
    return [r["result"] for r in results]


def call(fn, *args):
    return call_many([(fn, list(args))])[0]


def num(tag):
    return {"$num": tag}


# ---------------------------------------------------------------- exports

def test_exports_include_existing_and_new_functions():
    exports = _run({"mode": "exports"})["exports"]
    for name in (
        "validateCoordinates", "buildReportUrl", "fetchReport", "renderReport",
        "renderError", "setLoading", "errorMessageFromBody", "initApp",
        "PRESET_CITIES", "geolocationMessage", "categoryInfo", "gaugeFraction",
        "temperatureIndicator", "uvIndicator", "hourLabel", "findBestWorstHours",
        "chartGeometry", "suggestTiming", "formatBrowserTime",
    ):
        assert name in exports, name
    assert exports["categoryInfo"] == "function"
    assert exports["PRESET_CITIES"] == "object"


# ------------------------------------------------------------ categoryInfo

CATEGORIES = {
    "Good": "aqi-good",
    "Moderate": "aqi-moderate",
    "Unhealthy for Sensitive Groups": "aqi-usg",
    "Unhealthy": "aqi-unhealthy",
    "Very Unhealthy": "aqi-very-unhealthy",
    "Hazardous": "aqi-hazardous",
    "Unknown": "aqi-unknown",
}


def test_category_info_known_categories():
    results = call_many([("categoryInfo", [name]) for name in CATEGORIES])
    for (name, cls), info in zip(CATEGORIES.items(), results):
        assert info["name"] == name
        assert info["className"] == cls
        assert info["headline"] and info["interpretation"]
    assert len({r["headline"] for r in results}) == len(results)


def test_category_info_unknown_and_invalid_values():
    inputs = [None, "", "good", "Nonsense", "__proto__", "constructor", 5, {"a": 1}]
    for info in call_many([("categoryInfo", [v]) for v in inputs]):
        assert info["name"] == "Unknown"
        assert info["className"] == "aqi-unknown"
    assert call("categoryInfo", {"$undefined": True})["name"] == "Unknown"


# ------------------------------------------------------------ gaugeFraction

def test_gauge_fraction_clamp_and_invalid():
    cases = [
        (0, 0), (250, 0.5), (500, 1), (501, 1), (1000, 1), (-5, 0), (-0.001, 0),
        (125, 0.25), (num("Infinity"), 0), (num("-Infinity"), 0), (num("NaN"), 0),
        (None, 0), ("200", 0), ({"$undefined": True}, 0),
    ]
    results = call_many([("gaugeFraction", [v]) for v, _ in cases])
    for (v, expected), got in zip(cases, results):
        assert got == pytest.approx(expected), v


# --------------------------------------------------- indicator thresholds

def test_temperature_indicator_boundaries():
    cases = [
        (35, "hot"), (35.0001, "hot"), (50, "hot"), (34.9999, "mild"), (20, "mild"),
        (15.0001, "mild"), (15, "cool"), (14.9999, "cool"), (-10, "cool"),
        (None, "none"), (num("NaN"), "none"), (num("Infinity"), "none"),
    ]
    results = call_many([("temperatureIndicator", [v]) for v, _ in cases])
    for (v, level), got in zip(cases, results):
        assert got["level"] == level, v
    assert results[0]["text"] == "Hot: 35 \u00b0C or more"
    assert results[7]["text"] == "Cool: 15 \u00b0C or less"
    assert results[4]["text"] == "Between 15 \u00b0C and 35 \u00b0C"
    assert results[9]["text"] == "No reading available"


def test_uv_indicator_boundaries():
    cases = [
        (6, "high"), (6.0001, "high"), (11, "high"), (5.9999, "below"), (0, "below"),
        (None, "none"), (num("NaN"), "none"),
    ]
    results = call_many([("uvIndicator", [v]) for v, _ in cases])
    for (v, level), got in zip(cases, results):
        assert got["level"] == level, v
    assert results[0]["text"] == "High: UV index 6 or more"
    assert results[3]["text"] == "Below 6"
    assert results[5]["text"] == "No reading available"


# ---------------------------------------------------------------- hourLabel

def test_hour_label():
    cases = [
        ("2026-12-13T14:00", "14:00"),
        ("2026-12-13T09:30", "09:30"),
        ("2026-12-13 23:59", "23:59"),
        ("2026-12-13T00:00:00Z", "00:00"),
        (None, "n/a"),
        ({"$undefined": True}, "n/a"),
        (12, "n/a"),
        ("noon", "noon"),
        ("", ""),
    ]
    results = call_many([("hourLabel", [v]) for v, _ in cases])
    assert results == [e for _, e in cases]


# -------------------------------------------------- findBestWorstHours

def py_best_worst(hourly):
    count = 0
    best = worst = None
    for i, e in enumerate(hourly):
        if not isinstance(e, dict):
            continue
        a = e.get("aqi")
        if not isinstance(a, (int, float)) or isinstance(a, bool):
            continue
        count += 1
        if best is None or a < best[1]:
            best = (i, a)
        if worst is None or a > worst[1]:
            worst = (i, a)
    same = best is not None and best[1] == worst[1]
    return count, best, worst, same


def random_hourly(rng, max_len=30, null_rate=0.25, hi=600, small_ints=False):
    n = rng.randint(0, max_len)
    out = []
    for i in range(n):
        if rng.random() < null_rate:
            aqi = None
        elif small_ints:
            aqi = rng.randint(0, 5)
        else:
            aqi = rng.choice([rng.randint(0, hi), round(rng.uniform(0, hi), 1)])
        out.append({
            "time": "2026-12-13T%02d:00" % (i % 24) if i < 24 else "2026-12-14T%02d:00" % (i - 24),
            "aqi": aqi,
            "aqi_category": "Good",
            "temperature_c": None,
            "uv_index": None,
        })
    return out


def check_best_worst(hourly, got):
    count, best, worst, same = py_best_worst(hourly)
    assert got["count"] == count
    assert got["same"] == same
    if best is None:
        assert got["best"] is None and got["worst"] is None
        return
    assert got["best"]["index"] == best[0]
    assert got["best"]["entry"] == hourly[best[0]]
    assert got["worst"]["index"] == worst[0]
    assert got["worst"]["entry"] == hourly[worst[0]]


def test_best_worst_matches_reference_random():
    # Feature: frontend-dashboard-polish, Property 5: best and worst hour selection
    rng = random.Random(20261213)
    lists = [random_hourly(rng, small_ints=(k % 3 == 0)) for k in range(150)]
    results = call_many([("findBestWorstHours", [h]) for h in lists])
    for hourly, got in zip(lists, results):
        check_best_worst(hourly, got)


def test_best_worst_edge_cases():
    def e(aqi, t="2026-12-13T10:00"):
        return {"time": t, "aqi": aqi}

    tie = [e(40, "a"), e(10, "b"), e(10, "c"), e(90, "d"), e(90, "e")]
    r = call("findBestWorstHours", tie)
    assert r["best"]["index"] == 1 and r["worst"]["index"] == 3 and not r["same"]
    assert r["count"] == 5

    single = call("findBestWorstHours", [e(33)])
    assert single["same"] is True and single["count"] == 1
    assert single["best"]["index"] == 0 and single["worst"]["index"] == 0

    equal = call("findBestWorstHours", [e(7), e(7), e(7)])
    assert equal["same"] is True and equal["best"]["index"] == 0 and equal["worst"]["index"] == 0

    nulls = call("findBestWorstHours", [e(None), e(20), None, e(None), e(5)])
    assert nulls["count"] == 2 and nulls["best"]["index"] == 4 and nulls["worst"]["index"] == 1

    all_null = call("findBestWorstHours", [e(None), e(None), None])
    assert all_null == {"count": 0, "best": None, "worst": None, "same": False}

    for empty in ([], None):
        assert call("findBestWorstHours", empty) == {
            "count": 0, "best": None, "worst": None, "same": False,
        }


# ------------------------------------------------------------ chartGeometry

def py_runs(hourly):
    runs, open_run = [], False
    for i, e in enumerate(hourly):
        ok = isinstance(e, dict) and isinstance(e.get("aqi"), (int, float))
        if ok:
            if not open_run:
                runs.append([])
                open_run = True
            runs[-1].append(i)
        else:
            open_run = False
    return runs


def test_chart_geometry_random_properties():
    # Feature: frontend-dashboard-polish, Property 7: chart geometry
    rng = random.Random(77)
    cases = []
    for _ in range(150):
        hourly = random_hourly(rng, max_len=30, hi=700)
        if hourly and rng.random() < 0.7:
            current = dict(rng.choice(hourly))
        else:
            current = rng.choice([None, {"time": "1999-01-01T00:00", "aqi": 1}])
        cases.append((hourly, current))
    results = call_many([("chartGeometry", [h, c]) for h, c in cases])

    for (hourly, current), g in zip(cases, results):
        numeric = [i for i, e in enumerate(hourly) if e["aqi"] is not None]
        assert g["width"] == 640 and g["height"] == 260
        assert len(g["points"]) == len(numeric)
        assert [p["index"] for p in g["points"]] == numeric

        max_aqi = max([hourly[i]["aqi"] for i in numeric], default=0)
        y_max = min(max(50, math.ceil(max_aqi / 50) * 50), 500)
        assert g["yMax"] == y_max
        assert g["ticks"][0] == 0 and g["ticks"][-1] <= y_max

        for p in g["points"]:
            assert 44 - 1e-9 <= p["x"] <= 628 + 1e-9
            assert 16 - 1e-9 <= p["y"] <= 224 + 1e-9
        xs = [p["x"] for p in g["points"]]
        assert xs == sorted(xs)

        runs = py_runs(hourly)
        assert [[p["index"] for p in seg] for seg in g["segments"]] == runs

        expected_now = -1
        if current is not None:
            for i, e in enumerate(hourly):
                if e["time"] == current["time"]:
                    expected_now = i
                    break
        assert g["nowIndex"] == expected_now


def test_chart_geometry_fixed_cases():
    h = [
        {"time": "2026-12-13T00:00", "aqi": 0},
        {"time": "2026-12-13T01:00", "aqi": None},
        {"time": "2026-12-13T02:00", "aqi": 100},
    ]
    g = call("chartGeometry", h, h[2])
    assert g["yMax"] == 100 and g["nowIndex"] == 2
    assert len(g["segments"]) == 2
    assert g["points"][0]["y"] == pytest.approx(224)
    assert g["points"][1]["y"] == pytest.approx(16)
    assert g["points"][0]["x"] == pytest.approx(44)
    assert g["points"][1]["x"] == pytest.approx(628)

    over = call("chartGeometry", [{"time": "t", "aqi": 800}], None)
    assert over["yMax"] == 500 and over["points"][0]["y"] == pytest.approx(16)
    assert over["points"][0]["x"] == pytest.approx(336)

    empty = call("chartGeometry", [], None)
    assert empty["points"] == [] and empty["segments"] == []
    assert empty["yMax"] == 50 and empty["nowIndex"] == -1
    assert call("chartGeometry", None, None)["points"] == []


# ------------------------------------------------------------ suggestTiming

def py_suggest(hourly, current):
    if current is None:
        _, best, _, _ = py_best_worst(hourly)
        return ("none", -1) if best is None else ("best", best[0])
    a = current.get("aqi")
    t = current.get("time")
    if not isinstance(a, (int, float)) or not isinstance(t, str):
        return ("none", -1)
    now = next((i for i, e in enumerate(hourly) if e and e["time"] == t), -1)
    if now == -1:
        return ("none", -1)
    found = None
    for i in range(now + 1, len(hourly)):
        v = hourly[i]["aqi"]
        if v is None:
            continue
        if found is None or v < found[1]:
            found = (i, v)
    if found is None or not found[1] < a:
        return ("none", -1)
    return ("later", found[0])


def test_suggest_timing_matches_reference_random():
    rng = random.Random(4242)
    cases = []
    for _ in range(120):
        hourly = random_hourly(rng, max_len=24, small_ints=rng.random() < 0.4)
        if hourly and rng.random() < 0.85:
            current = dict(rng.choice(hourly))
        else:
            current = None
        cases.append((hourly, current))
    results = call_many([("suggestTiming", [h, c]) for h, c in cases])
    for (hourly, current), got in zip(cases, results):
        kind, index = py_suggest(hourly, current)
        assert got["kind"] == kind
        assert got["index"] == index
        if kind == "none":
            assert got["entry"] is None
        else:
            assert got["entry"] == hourly[index]


def test_suggest_timing_examples():
    h = [
        {"time": "a", "aqi": 80},
        {"time": "b", "aqi": 60},
        {"time": "c", "aqi": 30},
        {"time": "d", "aqi": 30},
        {"time": "e", "aqi": 90},
    ]
    r = call("suggestTiming", h, h[0])
    assert (r["kind"], r["index"]) == ("later", 2)  # earliest of equal lowest

    assert call("suggestTiming", h, h[2])["kind"] == "none"  # 30 is not strictly lower
    assert call("suggestTiming", h, h[4])["kind"] == "none"  # nothing later
    best = call("suggestTiming", h, None)
    assert (best["kind"], best["index"]) == ("best", 2)
    assert call("suggestTiming", [], None)["kind"] == "none"
    assert call("suggestTiming", [{"time": "a", "aqi": None}], None)["kind"] == "none"
    assert call("suggestTiming", h, {"time": "a", "aqi": None})["kind"] == "none"
    assert call("suggestTiming", h, {"time": "zzz", "aqi": 100})["kind"] == "none"


# -------------------------------------------------------- geolocationMessage

def test_geolocation_message_codes():
    msgs = call_many([("geolocationMessage", [c]) for c in (1, 2, 3, 0, 99, None)])
    denied, unavailable, timeout = msgs[0], msgs[1], msgs[2]
    assert len({denied, unavailable, timeout}) == 3
    assert "denied" in denied
    assert "took too long" in timeout
    assert msgs[3] == msgs[4] == msgs[5] == unavailable
    assert all("coordinates" in m for m in msgs)


# -------------------------------------------------------- validateCoordinates

def test_validate_coordinates():
    cases = [
        (("52.52", "13.41"), True), ((" 90 ", "-180"), True), (("-90", "180"), True),
        ((".5", "5."), True), (("+1", "-1"), True),
        (("90.0001", "0"), False), (("0", "180.0001"), False), (("-91", "0"), False),
        (("abc", "1"), False), (("", "1"), False), (("1", ""), False),
        (("1e2", "1"), False), (("NaN", "1"), False), (("Infinity", "1"), False),
        ((None, None), False),
    ]
    results = call_many([("validateCoordinates", list(a)) for a, _ in cases])
    for (a, ok), got in zip(cases, results):
        assert got["ok"] is ok, a
    assert results[0]["latitude"] == 52.52 and results[0]["longitude"] == 13.41
    assert results[5]["message"] == "Latitude must be between -90 and 90."
    assert results[6]["message"] == "Longitude must be between -180 and 180."
    assert results[8]["message"] == "Latitude and longitude must be numbers."


# ------------------------------------------------------------ buildReportUrl

def test_build_report_url():
    expect = "https://api.example.com/report?latitude=52.52&longitude=13.41"
    cases = [
        "https://api.example.com", "https://api.example.com/",
        "https://api.example.com///",
    ]
    results = call_many([("buildReportUrl", [b, "52.52", "13.41"]) for b in cases])
    assert results == [expect] * 3
    assert call("buildReportUrl", "", "1", "2") == "/report?latitude=1&longitude=2"
    assert call("buildReportUrl", None, 1.5, -2) == "/report?latitude=1.5&longitude=-2"
    assert call("buildReportUrl", "/", "+1", "2") == "/report?latitude=%2B1&longitude=2"


# ---------------------------------------------------------- formatBrowserTime

def test_format_browser_time():
    # A zoneless ISO string is parsed as local time by the harness, matching
    # the local getters used by formatBrowserTime.
    cases = [
        ("2026-12-13T14:05:00", "2026-12-13 14:05"),
        ("2026-01-02T03:04:59", "2026-01-02 03:04"),
        ("2026-12-31T23:59:59", "2026-12-31 23:59"),
        ("2024-02-29T00:00:00", "2024-02-29 00:00"),
    ]
    results = call_many([("formatBrowserTime", [{"$date": iso}]) for iso, _ in cases])
    assert results == [e for _, e in cases]
    for bad in (None, "2026-12-13", 5, {"$date": "not a date"}):
        assert call("formatBrowserTime", bad) == ""
    # Cross-check against Python for a random sample of local times.
    rng = random.Random(9)
    stamps = [
        datetime(rng.randint(2000, 2040), rng.randint(1, 12), rng.randint(1, 28),
                 rng.randint(0, 23), rng.randint(0, 59), rng.randint(0, 59))
        for _ in range(50)
    ]
    got = call_many([("formatBrowserTime", [{"$date": s.isoformat()}]) for s in stamps])
    assert got == [s.strftime("%Y-%m-%d %H:%M") for s in stamps]
