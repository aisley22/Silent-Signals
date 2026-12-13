"""Behaviour tests for the dashboard in frontend/app.js (task 9.4).

The REAL app.js runs under Node through tests/dashboard_harness.js (app mode)
with scripted fetch responses shaped like app/models.py (EnvironmentReport:
latitude, longitude, current, hourly, warnings; HourlyAnalysis: time, aqi,
aqi_category, temperature, uv_index, recommendations).

Implemented behaviour that differs from the wording of design.md (asserted as
implemented):
  * the guide's "Recommended action" is the fixed category headline, and the
    "Reason" is the first API recommendation (the rest are "Additional
    considerations");
  * a null current hour shows only an empty guide message and no timing, and
    never falls back to hourly[0];
  * the freshness line reads "Fetched at HH:MM (browser time)".

Feature: frontend-dashboard-polish
"""
import functools
import json
import random
import re
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node executable not found on PATH")

HERE = Path(__file__).parent
HARNESS = HERE / "dashboard_harness.js"
FRONTEND = HERE.parent / "frontend"

SVG_NS = "http:" + "//www.w3.org/2000/svg"
UNREACHABLE = "The service could not be reached. Please try again later."
COLD_START = "Our environmental service is waking up. This may take around a minute. Please wait..."
HINTS = {
    "network": "Check your internet connection, then try again.",
    "timeout": "The service did not respond in time.",
    "unavailable": "The environmental service is unavailable right now.",
}
GEO = {
    "unsupported": "Location sharing is not available in this browser. Choose a city or enter coordinates.",
    "denied": "Location permission was denied. Choose a city or enter coordinates.",
    "unavailable": "Your location could not be determined. Choose a city or enter coordinates.",
    "timeout": "Finding your location took too long. Try again, choose a city or enter coordinates.",
}
CATEGORY = {
    "Good": ("aqi-good", "Good conditions"),
    "Moderate": ("aqi-moderate", "Acceptable conditions"),
    "Unhealthy for Sensitive Groups": ("aqi-usg", "Take care if you are sensitive"),
    "Unhealthy": ("aqi-unhealthy", "Poor conditions"),
    "Very Unhealthy": ("aqi-very-unhealthy", "Very poor conditions"),
    "Hazardous": ("aqi-hazardous", "Hazardous conditions"),
    "Unknown": ("aqi-unknown", "Assessment unavailable"),
}
DELHI_URL = "/report?latitude=28.6139&longitude=77.209"
SAMPLE_URL = "/report?latitude=52.52&longitude=13.41"
DEFAULT_RECS = ["Wear a mask outdoors.", "Keep windows closed.", "Avoid heavy exercise."]


# ------------------------------------------------------------------ helpers

def run(steps=(), responses=(), **extra):
    scenario = {"mode": "app", "steps": list(steps), "responses": list(responses)}
    scenario.update(extra)
    proc = subprocess.run(
        [NODE, str(HARNESS)], input=json.dumps(scenario),
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert proc.returncode in (0, 2), proc.stderr
    snap = json.loads(proc.stdout)
    assert "error" not in snap, snap.get("error")
    assert snap["listenerErrors"] == []
    return snap


def walk(node):
    yield node
    for child in node["children"]:
        yield from walk(child)


def by_class(node, cls, tag=None):
    return [n for n in walk(node)
            if cls in n["className"].split() and (tag is None or n["tag"] == tag)]


def first(node, cls, tag=None):
    found = by_class(node, cls, tag)
    assert found, "no element with class " + cls
    return found[0]


def text_of(node):
    return node["textContent"]


def fmt(value):
    """Format a number as JavaScript String(value) does for these inputs."""
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    return repr(value)


def category_for(aqi):
    if aqi is None:
        return "Unknown"
    for limit, name in ((50, "Good"), (100, "Moderate"), (150, "Unhealthy for Sensitive Groups"),
                        (200, "Unhealthy"), (300, "Very Unhealthy")):
        if aqi <= limit:
            return name
    return "Hazardous"


def make_hour(h, aqi, temperature=20.5, uv_index=3.0, recs=None, category=None):
    return {
        "time": f"2026-12-13T{h:02d}:00",
        "aqi": aqi,
        "aqi_category": category if category is not None else category_for(aqi),
        "temperature": temperature,
        "uv_index": uv_index,
        "recommendations": list(DEFAULT_RECS if recs is None else recs),
    }


def make_report(aqis=None, current_index=14, warnings=(), recs=None, **current_overrides):
    """Valid EnvironmentReport: current (copy of one hour) + 24 hourly entries."""
    if aqis is None:
        aqis = [40 + 3 * h for h in range(24)]
    hourly = [make_hour(h, a, recs=recs) for h, a in enumerate(aqis)]
    current = None
    if current_index is not None and current_index < len(hourly):
        current = dict(hourly[current_index])
        current.update(current_overrides)
    return {"latitude": 52.52, "longitude": 13.41, "current": current,
            "hourly": hourly, "warnings": list(warnings)}


def ok(report):
    return {"status": 200, "body": report}


def coords(lat="52.52", lon="13.41"):
    return [{"op": "type", "target": "latitude", "value": lat},
            {"op": "type", "target": "longitude", "value": lon}]


SUBMIT = {"op": "submit"}


def load(report, extra_steps=(), **kw):
    return run(coords() + [SUBMIT] + list(extra_steps), [ok(report)], **kw)


def guide_rows(snap):
    card = first(snap["results"], "guide-card")
    dl = [n for n in walk(card) if n["tag"] == "dl"]
    if not dl:
        return card, {}
    kids = dl[0]["children"]
    return card, {kids[i]["textContent"]: kids[i + 1] for i in range(0, len(kids), 2)}


# ------------------------------------------------- location selection UI

def test_preset_click_fills_coordinates_label_and_pressed():
    snap = run([{"op": "click", "target": {"preset": "Delhi"}}])
    assert snap["inputs"] == {"latitude": "28.6139", "longitude": "77.2090"}
    assert snap["selectedLocation"]["textContent"] == "Delhi"
    assert {p["text"]: p["pressed"] for p in snap["presets"]} == {
        "Delhi": "true", "Mumbai": "false", "Bengaluru": "false", "Berlin": "false"}
    assert snap["fetchCalls"] == []


def test_switching_preset_moves_pressed_state():
    snap = run([{"op": "click", "target": {"preset": "Delhi"}},
                {"op": "click", "target": {"preset": "Berlin"}}])
    assert snap["selectedLocation"]["textContent"] == "Berlin"
    assert [p["pressed"] for p in snap["presets"]] == ["false", "false", "false", "true"]


def test_sample_button_fills_sample_location():
    snap = run([{"op": "click", "target": {"preset": "Delhi"}},
                {"op": "click", "target": "sample-button"}])
    assert snap["inputs"] == {"latitude": "52.52", "longitude": "13.41"}
    assert snap["selectedLocation"]["textContent"] == "Sample location"
    assert all(p["pressed"] == "false" for p in snap["presets"])


@pytest.mark.parametrize("field", ["latitude", "longitude"])
def test_manual_edit_resets_label_to_custom_location(field):
    snap = run([{"op": "click", "target": {"preset": "Mumbai"}},
                {"op": "type", "target": field, "value": "1"}])
    assert snap["selectedLocation"]["textContent"] == "Custom location"
    assert all(p["pressed"] == "false" for p in snap["presets"])


def test_initial_state_has_no_request_and_no_timers():
    snap = run([{"op": "advance", "ms": 200000}])
    assert snap["fetchCalls"] == []
    assert snap["timers"] == []
    assert snap["selectedLocation"]["textContent"] == "No location selected"


# ----------------------------------------------------- coordinate checks

def test_valid_coordinates_send_exactly_one_request():
    snap = load(make_report())
    assert snap["fetchUrls"] == [SAMPLE_URL]


def test_preset_submit_uses_preset_coordinates_and_base_url():
    snap = run([{"op": "click", "target": {"preset": "Delhi"}}, SUBMIT], [ok(make_report())])
    assert snap["fetchUrls"] == [DELHI_URL]
    snap = run([{"op": "click", "target": {"preset": "Delhi"}}, SUBMIT], [ok(make_report())],
               base="https://api.example.test/")
    assert snap["fetchUrls"] == ["https://api.example.test" + DELHI_URL]


@pytest.mark.parametrize("lat,lon,message", [
    ("", "13", "Latitude and longitude must be numbers."),
    ("abc", "13", "Latitude and longitude must be numbers."),
    ("1e2", "0", "Latitude and longitude must be numbers."),
    ("52", "NaN", "Latitude and longitude must be numbers."),
    ("91", "0", "Latitude must be between -90 and 90."),
    ("-90.5", "0", "Latitude must be between -90 and 90."),
    ("0", "180.1", "Longitude must be between -180 and 180."),
    ("0", "-181", "Longitude must be between -180 and 180."),
])
def test_invalid_coordinates_show_message_and_send_nothing(lat, lon, message):
    snap = run(coords(lat, lon) + [SUBMIT], [ok(make_report())])
    assert snap["fetchCalls"] == []
    err = first(snap["results"], "error")
    assert err["textContent"] == message
    assert err["attrs"]["role"] == "alert"
    assert snap["status"]["textContent"] == ""
    assert snap["lastUpdated"]["textContent"] == "No report loaded"
    assert snap["retryButton"]["hidden"] is True
    assert snap["submitButton"]["disabled"] is False


@pytest.mark.parametrize("lat,lon", [("90", "180"), ("-90", "-180"), ("0", "0"), (" 12.5 ", "+3")])
def test_boundary_coordinates_are_accepted(lat, lon):
    snap = run(coords(lat, lon) + [SUBMIT], [ok(make_report())])
    assert len(snap["fetchCalls"]) == 1


# ------------------------------------------------------- success rendering

def test_success_renders_aqi_category_gauge_and_two_metric_cards():
    report = make_report([57] * 24, temperature=36.5, uv_index=7.0)
    snap = load(report)
    results = snap["results"]
    hero = first(results, "hero")
    assert "aqi-moderate" in hero["className"].split()
    assert first(hero, "aqi-value")["textContent"] == "57"
    assert first(hero, "aqi-category")["textContent"] == "Moderate"
    assert first(hero, "aqi-headline")["textContent"] == "Acceptable conditions"
    assert first(hero, "aqi-interpretation")["textContent"] == "Air quality is in the Moderate category."

    gauge = first(results, "gauge", "svg")
    assert gauge["ns"] == SVG_NS
    assert gauge["attrs"]["role"] == "img"
    assert gauge["attrs"]["aria-label"] == "AQI 57 of 500, Moderate"
    assert "aqi-moderate" in gauge["className"].split()
    assert all(c["ns"] == SVG_NS for c in walk(gauge))

    cards = by_class(results, "metric-card")
    assert len(cards) == 2
    titles = [first(c, "metric-label")["textContent"] for c in cards]
    assert titles == ["Temperature (\u00b0C)", "UV Index"]
    assert first(cards[0], "metric-value")["textContent"] == "36.5 \u00b0C"
    assert first(cards[0], "metric-indicator")["textContent"] == "Hot: 35 \u00b0C or more"
    assert "metric-hot" in first(cards[0], "metric-indicator")["className"].split()
    assert first(cards[1], "metric-value")["textContent"] == "7"
    assert first(cards[1], "metric-indicator")["textContent"] == "High: UV index 6 or more"
    assert "metric-high" in first(cards[1], "metric-indicator")["className"].split()
    # Only Temperature and UV Index: no other metric card kinds.
    assert len(by_class(results, "metrics")) == 1
    assert first(results, "metric-icon", "svg")["attrs"]["aria-hidden"] == "true"


@pytest.mark.parametrize("category", list(CATEGORY))
def test_all_seven_categories_render_text_and_class(category):
    css, headline = CATEGORY[category]
    aqi = None if category == "Unknown" else 120
    snap = load(make_report([aqi] * 24, aqi_category=category))
    hero = first(snap["results"], "hero")
    assert css in hero["className"].split()
    assert first(hero, "aqi-category")["textContent"] == category
    assert first(hero, "aqi-headline")["textContent"] == headline
    assert css in first(snap["results"], "gauge", "svg")["className"].split()


def test_unrecognised_category_is_shown_as_unknown():
    snap = load(make_report([80] * 24, aqi_category="Excellent!"))
    hero = first(snap["results"], "hero")
    assert first(hero, "aqi-category")["textContent"] == "Unknown"
    assert "aqi-unknown" in hero["className"].split()


def test_null_aqi_gauge_label_and_value():
    snap = load(make_report([None] * 24))
    assert first(snap["results"], "aqi-value")["textContent"] == "n/a"
    assert first(snap["results"], "gauge", "svg")["attrs"]["aria-label"] == "AQI not available, Unknown"


@pytest.mark.parametrize("temp,uv,t_text,t_ind,t_cls,uv_text,uv_ind,uv_cls", [
    (35.0, 6.0, "35 \u00b0C", "Hot: 35 \u00b0C or more", "metric-hot", "6", "High: UV index 6 or more", "metric-high"),
    (15.0, 5.9, "15 \u00b0C", "Cool: 15 \u00b0C or less", "metric-cool", "5.9", "Below 6", "metric-below"),
    (22.5, 0.0, "22.5 \u00b0C", "Between 15 \u00b0C and 35 \u00b0C", "metric-mild", "0", "Below 6", "metric-below"),
    (-3.0, 11.0, "-3 \u00b0C", "Cool: 15 \u00b0C or less", "metric-cool", "11", "High: UV index 6 or more", "metric-high"),
    (None, None, "n/a", "No reading available", "metric-none", "n/a", "No reading available", "metric-none"),
])
def test_temperature_and_uv_cards(temp, uv, t_text, t_ind, t_cls, uv_text, uv_ind, uv_cls):
    snap = load(make_report(temperature=temp, uv_index=uv))
    t_card, uv_card = by_class(snap["results"], "metric-card")
    assert first(t_card, "metric-value")["textContent"] == t_text
    assert first(t_card, "metric-indicator")["textContent"] == t_ind
    assert t_cls in first(t_card, "metric-indicator")["className"].split()
    assert first(uv_card, "metric-value")["textContent"] == uv_text
    assert first(uv_card, "metric-indicator")["textContent"] == uv_ind
    assert uv_cls in first(uv_card, "metric-indicator")["className"].split()


# ------------------------------------------------------------ hourly chart

def points(snap):
    return by_class(snap["results"], "chart-point", "circle")


def label(h, aqi, current=False):
    text = f"{h:02d}:00, AQI {fmt(aqi)}, {category_for(aqi)}"
    return text + (" (current hour)" if current else "")


def test_chart_has_one_point_per_numeric_aqi_with_now_marker():
    aqis = [40 + h for h in range(24)]
    snap = load(make_report(aqis))
    pts = points(snap)
    assert len(pts) == 24
    assert all(p["ns"] == SVG_NS and p["attrs"]["tabindex"] == "0" for p in pts)
    assert [p["attrs"]["aria-label"] for p in pts] == [label(h, a, h == 14) for h, a in enumerate(aqis)]
    ring = by_class(snap["results"], "chart-now")
    assert len(ring) == 1
    assert (ring[0]["attrs"]["cx"], ring[0]["attrs"]["cy"]) == (pts[14]["attrs"]["cx"], pts[14]["attrs"]["cy"])
    assert first(snap["results"], "chart-now-label")["textContent"] == "Now"
    assert len(by_class(snap["results"], "chart-line")) == 1
    chart = first(snap["results"], "chart", "svg")
    assert chart["attrs"]["aria-label"].startswith("Hourly AQI chart with 24 readings.")


def test_chart_null_values_leave_gaps():
    aqis = [50] * 24
    for h in (3, 4, 10, 23):
        aqis[h] = None
    snap = load(make_report(aqis))
    assert len(points(snap)) == 20
    # runs: 0-2, 5-9, 11-22
    assert len(by_class(snap["results"], "chart-line")) == 3


def test_chart_hover_focus_click_and_keys_update_readout():
    aqis = [60 + 2 * h for h in range(24)]
    target = lambda i: {"selector": "circle.chart-point", "within": "results", "index": i}
    snap = load(make_report(aqis), [
        {"op": "snapshot", "name": "initial"},
        {"op": "focus", "target": target(3)}, {"op": "snapshot", "name": "focus"},
        {"op": "click", "target": target(5)}, {"op": "snapshot", "name": "click"},
        {"op": "hover", "target": target(7)}, {"op": "snapshot", "name": "hover"},
        {"op": "keydown", "target": target(9), "key": "Enter"}, {"op": "snapshot", "name": "enter"},
        {"op": "keydown", "target": target(11), "key": " "}, {"op": "snapshot", "name": "space"},
        {"op": "keydown", "target": target(13), "key": "a"}, {"op": "snapshot", "name": "other"},
        {"op": "focus", "target": target(14)}, {"op": "snapshot", "name": "now"},
    ])
    readout = {s["name"]: text_of(first(s["results"], "chart-readout")) for s in snap["snapshots"]}
    assert readout["initial"] == "Select an hour on the chart to see its AQI."
    assert readout["focus"] == label(3, aqis[3])
    assert readout["click"] == label(5, aqis[5])
    assert readout["hover"] == label(7, aqis[7])
    assert readout["enter"] == label(9, aqis[9])
    assert readout["space"] == label(11, aqis[11])
    assert readout["other"] == readout["space"]
    assert readout["now"] == label(14, aqis[14], True)
    assert first(snap["results"], "chart-readout")["attrs"]["aria-live"] == "polite"


def test_best_and_worst_callouts_first_entry_wins_ties():
    aqis = [70] * 24
    aqis[5] = aqis[9] = 20
    aqis[12] = aqis[20] = 180
    aqis[2] = None
    snap = load(make_report(aqis))
    assert text_of(first(snap["results"], "callout-best")) == "Best hour: " + label(5, 20)
    assert text_of(first(snap["results"], "callout-worst")) == "Worst hour: " + label(12, 180)
    assert snap["results"] is not None and not by_class(snap["results"], "callout-same")


def test_same_value_case_shows_single_callout():
    snap = load(make_report([75] * 24))
    callouts = by_class(snap["results"], "callout")
    assert [text_of(c) for c in callouts] == ["AQI is the same across the available hours: 75."]
    assert not by_class(snap["results"], "callout-best")
    assert not by_class(snap["results"], "callout-worst")


def test_empty_hourly_shows_message_and_no_chart_or_table():
    report = make_report()
    report["hourly"] = []
    snap = load(report)
    assert "No hourly data is available." in text_of(snap["results"])
    assert not points(snap)
    assert not [n for n in walk(snap["results"]) if n["tag"] == "table"]
    assert first(snap["results"], "aqi-value")["textContent"] == "82"  # the current hour is still shown


def test_all_null_hourly_aqi_shows_message_without_chart():
    snap = load(make_report([None] * 24))
    assert "No hourly AQI values are available." in text_of(snap["results"])
    assert not points(snap)
    assert [n for n in walk(snap["results"]) if n["tag"] == "table"]  # table still present


def test_partial_hourly_list_and_current_missing_from_it():
    report = make_report([30, 90, None, 45, 200], current_index=1)
    snap = load(report)
    pts = points(snap)
    assert [p["attrs"]["aria-label"] for p in pts] == [
        label(0, 30), label(1, 90, True), label(3, 45), label(4, 200)]
    assert len(by_class(snap["results"], "chart-line")) == 2
    # a current hour that is not in the hourly list gets no marker
    report["current"] = make_hour(14, 90)
    snap = load(report)
    assert not by_class(snap["results"], "chart-now")
    assert len(points(snap)) == 4


def test_single_hourly_point():
    snap = load(make_report([42], current_index=0))
    assert len(points(snap)) == 1
    assert [text_of(c) for c in by_class(snap["results"], "callout")] == [
        "AQI is the same across the available hours: 42."]


# ----------------------------------------------------------- activity guide

def test_guide_content_comes_from_category_mapping_and_api_recommendations():
    recs = ["Reduce time outdoors.", "Close windows.", "Use a purifier."]
    snap = load(make_report([160] * 24, recs=recs))
    card, rows = guide_rows(snap)
    assert text_of(first(card, "guide-action")) == "Poor conditions"
    assert text_of(rows["Current assessment"]) == "Unhealthy, AQI 160"
    assert text_of(rows["Recommended action"]) == "Poor conditions"
    assert text_of(rows["Reason"]) == "Reduce time outdoors."
    assert [text_of(li) for li in by_class(rows["Additional considerations"], "guide-list")[0]["children"]] == recs[1:]
    assert "Suggested timing" not in rows  # no later lower hour


def test_guide_one_recommendation_has_reason_only_and_none_has_neither():
    _, rows = guide_rows(load(make_report(recs=["Only one."])))
    assert text_of(rows["Reason"]) == "Only one."
    assert "Additional considerations" not in rows
    _, rows = guide_rows(load(make_report(recs=[])))
    assert "Reason" not in rows and "Additional considerations" not in rows
    assert "Recommended action" in rows


@pytest.mark.parametrize("category", [c for c in CATEGORY])
def test_guide_action_is_category_headline(category):
    snap = load(make_report([100] * 24, aqi_category=category))
    assert text_of(first(snap["results"], "guide-action")) == CATEGORY[category][1]


def test_guide_later_timing_picks_earliest_lowest_later_hour():
    aqis = [80] * 24
    aqis[17] = aqis[19] = 30
    aqis[16] = 55
    aqis[10] = 5  # earlier than now: ignored
    snap = load(make_report(aqis))
    _, rows = guide_rows(snap)
    assert text_of(rows["Suggested timing"]) == "Later today, 17:00, AQI 30, Good (currently AQI 80)."
    assert "guide-timing" in rows["Suggested timing"]["className"].split()


@pytest.mark.parametrize("later", [80, 95, None])
def test_guide_no_timing_when_no_later_hour_is_lower(later):
    aqis = [80] * 24
    for h in range(15, 24):
        aqis[h] = later
    aqis[3] = 1
    _, rows = guide_rows(load(make_report(aqis)))
    assert "Suggested timing" not in rows


def test_null_current_shows_only_empty_guide_and_no_fallback_to_first_hour():
    report = make_report([11] * 24, current_index=None)
    snap = load(report)
    results = snap["results"]
    card, rows = guide_rows(snap)
    assert rows == {}
    assert text_of(first(card, "empty")) == "No assessment is available for this location."
    assert "Suggested timing" not in text_of(card)
    assert not by_class(results, "aqi-value")
    assert not by_class(results, "metrics")
    assert text_of(first(first(results, "hero"), "empty")) == "No current-hour data is available."
    assert "aqi-unknown" in first(results, "hero")["className"].split()
    assert len(points(snap)) == 24  # the chart still shows hourly data
    assert not by_class(results, "chart-now")


def test_empty_data_message_when_nothing_is_returned():
    report = make_report(current_index=None)
    report["hourly"] = []
    text = text_of(load(report)["results"])
    assert "The service returned no environmental data for this location." in text
    assert "No current-hour data is available." in text
    assert "No hourly data is available." in text
    assert "No assessment is available for this location." in text


def test_warnings_are_listed():
    snap = load(make_report(warnings=["Air quality data missing", "UV is stale"]))
    items = [text_of(li) for li in by_class(snap["results"], "warnings")[0]["children"]]
    assert items == ["Air quality data missing", "UV is stale"]


def test_disclaimer_is_in_page_outside_results():
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    disclaimer = re.search(r'<p id="disclaimer"[^>]*>([^<]+)</p>', html)
    assert disclaimer and "not medical advice" in disclaimer.group(1)
    results_close = html.index("</main>")
    assert html.index('id="disclaimer"') > results_close > html.index('id="results"')
    snap = load(make_report())
    assert disclaimer.group(1).strip() not in text_of(snap["results"])


# ---------------------------------------------------------------- freshness

def test_freshness_reading_time_and_fetched_at():
    snap = load(make_report())
    fresh = first(snap["results"], "freshness")
    assert text_of(first(fresh, "reading-time")) == (
        "Reading time (location local time, as returned by Open-Meteo): 2026-12-13T14:00")
    assert text_of(first(fresh, "fetched-time")) == "Fetched at 14:05 (browser time)"
    assert snap["lastUpdated"]["textContent"] == (
        "Reading time 2026-12-13T14:00 (location local time, as returned by Open-Meteo)"
        " \u00b7 Fetched at 14:05 (browser time)")


def test_freshness_with_other_clock_and_missing_reading_time():
    snap = load(make_report(time=None), now="2026-01-02T03:07:00")
    assert text_of(first(snap["results"], "reading-time")) == "Reading time unavailable"
    assert text_of(first(snap["results"], "fetched-time")) == "Fetched at 03:07 (browser time)"
    assert snap["lastUpdated"]["textContent"] == "Reading time unavailable \u00b7 Fetched at 03:07 (browser time)"


def test_freshness_with_null_current():
    snap = load(make_report(current_index=None))
    assert text_of(first(snap["results"], "reading-time")) == "Reading time unavailable"
    assert "Fetched at 14:05" in snap["lastUpdated"]["textContent"]


# ------------------------------------------------ loading, cold start, state

def test_loading_state_disables_submit_and_clears_old_report():
    pending = {"manual": True}
    snap = run(coords() + [SUBMIT, {"op": "snapshot", "name": "loading"},
                           {"op": "resolve", **ok(make_report())}],
               [pending])
    loading = snap["snapshots"][0]
    assert text_of(first(loading["results"], "loading")) == "Loading report\u2026"
    assert loading["submitButton"]["disabled"] is True
    assert snap["submitButton"]["disabled"] is False
    assert not by_class(snap["results"], "loading")
    assert by_class(snap["results"], "aqi-value")


def test_double_submit_and_disabled_click_send_one_request():
    snap = run(coords() + [SUBMIT, SUBMIT, {"op": "click", "target": "submit-button"}, SUBMIT],
               [{"manual": True}])
    assert len(snap["fetchCalls"]) == 1
    assert snap["stepLog"][-2].get("dispatched") is False


def test_cold_start_notice_after_8s_only_in_status():
    snap = run(coords() + [
        SUBMIT,
        {"op": "advance", "ms": 7999}, {"op": "snapshot", "name": "early"},
        {"op": "advance", "ms": 1}, {"op": "snapshot", "name": "late"},
        {"op": "resolve", **ok(make_report())},
    ], [{"manual": True}])
    early, late = snap["snapshots"]
    assert early["status"]["textContent"] == ""
    assert late["status"]["textContent"] == COLD_START
    assert "waking up" not in text_of(late["results"])
    assert text_of(first(late["results"], "loading")) == "Loading report\u2026"
    assert snap["status"]["textContent"] == ""
    assert "waking up" not in text_of(snap["results"])
    assert snap["timers"] == []


def test_cold_start_notice_never_shown_when_response_is_fast():
    snap = load(make_report(), [{"op": "advance", "ms": 60000}])
    assert snap["status"]["textContent"] == ""
    assert snap["timers"] == []


def test_fire_timers_fires_notice_and_timeout_so_notice_is_replaced_by_hint():
    # fire-timers fires every pending timer, including the 75 s request timeout.
    snap = run(coords() + [SUBMIT, {"op": "fire-timers"}], [{"manual": True}])
    assert snap["status"]["textContent"] == HINTS["timeout"]
    assert "waking up" not in snap["status"]["textContent"] + text_of(snap["results"])
    assert snap["timers"] == []


def test_new_request_clears_previous_results_and_header():
    snap = run(coords() + [SUBMIT, SUBMIT, {"op": "snapshot", "name": "s"}],
               [ok(make_report([57] * 24)), {"manual": True}])
    during = snap["snapshots"][0]
    assert len(snap["fetchCalls"]) == 2
    assert not by_class(during["results"], "aqi-value")
    assert [text_of(n) for n in by_class(during["results"], "loading")] == ["Loading report\u2026"]
    assert during["lastUpdated"]["textContent"] == ""


def test_failure_after_success_leaves_no_stale_data():
    snap = run(coords() + [SUBMIT, SUBMIT],
               [ok(make_report([57] * 24)), {"throws": True}])
    assert not by_class(snap["results"], "aqi-value")
    assert not by_class(snap["results"], "chart")
    assert text_of(first(snap["results"], "error")) == UNREACHABLE
    assert snap["lastUpdated"]["textContent"] == "No report loaded"


# ------------------------------------------------------------ failure kinds

FAILURES = {
    "network": dict(responses=[{"throws": True}], steps=[],
                    message=UNREACHABLE, hint=HINTS["network"], retry=True),
    "timeout": dict(responses=[{"manual": True}], steps=[{"op": "advance", "ms": 75000}],
                    message=UNREACHABLE, hint=HINTS["timeout"], retry=True),
    "5xx-envelope": dict(responses=[{"status": 503, "body": {"error": {"code": "upstream", "message": "Upstream is down."}}}],
                         steps=[], message="Upstream is down.", hint=HINTS["unavailable"], retry=True),
    "5xx-plain": dict(responses=[{"status": 500, "body": {"detail": "boom"}}], steps=[],
                      message=UNREACHABLE, hint=HINTS["unavailable"], retry=True),
    "non-json": dict(responses=[{"status": 200, "rawText": "<html>oops</html>"}], steps=[],
                     message=UNREACHABLE, hint=HINTS["unavailable"], retry=True),
    "200-not-a-report": dict(responses=[{"status": 200, "body": {"hello": "world"}}], steps=[],
                             message=UNREACHABLE, hint=HINTS["unavailable"], retry=True),
    "422-envelope": dict(responses=[{"status": 422, "body": {"error": {"code": "invalid_coordinates", "message": "Latitude is out of range."}}}],
                         steps=[], message="Latitude is out of range.", hint="", retry=False),
    "422-plain": dict(responses=[{"status": 422, "body": {"detail": []}}], steps=[],
                      message=UNREACHABLE, hint=HINTS["unavailable"], retry=True),
}


@pytest.mark.parametrize("name", list(FAILURES))
def test_failure_kind_message_hint_and_retry_visibility(name):
    spec = FAILURES[name]
    snap = run(coords() + [SUBMIT] + spec["steps"], spec["responses"])
    err = first(snap["results"], "error")
    assert text_of(err) == spec["message"]
    assert err["attrs"]["role"] == "alert"
    assert snap["status"]["textContent"] == spec["hint"]
    assert snap["retryButton"]["hidden"] is (not spec["retry"])
    assert snap["lastUpdated"]["textContent"] == "No report loaded"
    assert snap["submitButton"]["disabled"] is False
    assert snap["timers"] == []
    assert len(snap["fetchCalls"]) == 1  # no auto-retry


def test_timeout_happens_at_75_seconds_not_before():
    snap = run(coords() + [SUBMIT, {"op": "advance", "ms": 74999}, {"op": "snapshot", "name": "before"},
                           {"op": "advance", "ms": 1}], [{"manual": True}])
    before = snap["snapshots"][0]
    assert by_class(before["results"], "loading") and not by_class(before["results"], "error")
    assert before["status"]["textContent"] == COLD_START
    assert snap["fetchCalls"][0]["aborted"] is True
    assert snap["status"]["textContent"] == HINTS["timeout"]


def test_no_automatic_retry_after_failure():
    snap = run(coords() + [SUBMIT, {"op": "advance", "ms": 600000}, {"op": "fire-timers"}],
               [{"throws": True}, ok(make_report())])
    assert len(snap["fetchCalls"]) == 1
    assert snap["retryButton"]["hidden"] is False


def test_each_retry_click_sends_exactly_one_request_with_same_url():
    snap = run(coords() + [SUBMIT,
                           {"op": "click", "target": "retry-button"}, {"op": "snapshot", "name": "one"},
                           {"op": "click", "target": "retry-button"}],
               [{"throws": True}, {"throws": True}, {"throws": True}])
    assert snap["snapshots"][0]["fetchUrls"] == [SAMPLE_URL] * 2
    assert snap["fetchUrls"] == [SAMPLE_URL] * 3
    assert snap["retryButton"]["hidden"] is False


def test_successful_retry_renders_report_and_hides_retry():
    snap = run(coords() + [SUBMIT, {"op": "click", "target": "retry-button"}],
               [{"throws": True}, ok(make_report([57] * 24))])
    assert len(snap["fetchCalls"]) == 2
    assert snap["retryButton"]["hidden"] is True
    assert first(snap["results"], "aqi-value")["textContent"] == "57"
    assert snap["status"]["textContent"] == ""


def test_retry_repeats_original_request_and_label_even_after_edits():
    snap = run([{"op": "click", "target": {"preset": "Delhi"}}, SUBMIT,
                {"op": "type", "target": "latitude", "value": "1"},
                {"op": "click", "target": "retry-button"}],
               [{"throws": True}, ok(make_report())])
    assert snap["fetchUrls"] == [DELHI_URL, DELHI_URL]
    assert snap["selectedLocation"]["textContent"] == "Delhi"


def test_invalid_input_after_failure_hides_retry():
    snap = run(coords() + [SUBMIT] + coords("abc", "1") + [SUBMIT], [{"throws": True}])
    assert snap["retryButton"]["hidden"] is True
    assert len(snap["fetchCalls"]) == 1


def test_retry_hidden_while_request_in_flight():
    snap = run(coords() + [SUBMIT, {"op": "click", "target": "retry-button"}, {"op": "snapshot", "name": "s"}],
               [{"throws": True}, {"manual": True}])
    assert snap["snapshots"][0]["retryButton"]["hidden"] is True


# ------------------------------------------------------------- geolocation

def test_geolocation_success_fills_inputs_without_fetching():
    snap = run([{"op": "click", "target": "locate-button"}],
               geolocation={"mode": "success", "latitude": 48.85661, "longitude": 2.35222})
    assert snap["inputs"] == {"latitude": "48.8566", "longitude": "2.3522"}
    assert snap["selectedLocation"]["textContent"] == "My location"
    assert snap["status"]["textContent"] == ""
    assert snap["fetchCalls"] == []
    assert len(snap["geoCalls"]) == 1
    assert snap["locateButton"]["disabled"] is False
    assert all(p["pressed"] == "false" for p in snap["presets"])


@pytest.mark.parametrize("mode,key", [("denied", "denied"), ("unavailable", "unavailable"),
                                      ("timeout", "timeout"), ("throws", "unavailable"),
                                      ("absent", "unsupported"), ("no-navigator", "unsupported")])
def test_geolocation_failures_show_message_and_manual_input_still_works(mode, key):
    snap = run([{"op": "click", "target": "locate-button"}, {"op": "snapshot", "name": "after-geo"}]
               + coords() + [SUBMIT],
               [ok(make_report([57] * 24))], geolocation={"mode": mode})
    after = snap["snapshots"][0]
    assert after["status"]["textContent"] == GEO[key]
    assert after["fetchCalls"] == []
    assert after["locateButton"]["disabled"] is False
    assert snap["fetchUrls"] == [SAMPLE_URL]
    assert first(snap["results"], "aqi-value")["textContent"] == "57"


def test_geolocation_pending_disables_locate_then_manual_success():
    snap = run([{"op": "click", "target": "locate-button"}, {"op": "snapshot", "name": "pending"},
                {"op": "geo-success", "latitude": 10.0, "longitude": -20.5}],
               geolocation={"mode": "manual"})
    assert snap["snapshots"][0]["locateButton"]["disabled"] is True
    assert snap["inputs"] == {"latitude": "10.0000", "longitude": "-20.5000"}
    assert snap["fetchCalls"] == []


# ------------------------------------------------------- seeded properties

HOURS_CHOICES = [24, 24, 24, 24, 12, 5, 1, 0]
SAMPLE_RECS = ["Wear a mask outdoors.", "Limit outdoor activity to 2 hours.", "Keep windows closed.",
               "Sensitive groups should stay indoors.", "Drink water."]
SAMPLE_WARNINGS = ["Air quality data missing for 3 hours.", "UV data is stale.", "Temperature estimated."]


def random_report(seed):
    rng = random.Random(seed)
    n = rng.choice(HOURS_CHOICES)
    hourly = []
    for h in range(n):
        aqi = None if rng.random() < 0.15 else rng.randint(0, 500)
        hourly.append({
            "time": f"2026-12-13T{h:02d}:00" if rng.random() > 0.03 else None,
            "aqi": aqi,
            "aqi_category": category_for(aqi),
            "temperature": None if rng.random() < 0.1 else round(rng.uniform(-30, 48), 1),
            "uv_index": None if rng.random() < 0.1 else round(rng.uniform(0, 13), 1),
            "recommendations": rng.sample(SAMPLE_RECS, rng.randint(0, 4)),
        })
    kind = rng.random()
    if kind < 0.15 or not hourly:
        current = None if kind < 0.15 else make_hour(14, rng.randint(0, 500))
    else:
        current = dict(rng.choice(hourly))
        current["recommendations"] = list(current["recommendations"])
    return {
        "latitude": round(rng.uniform(-90, 90), 4),
        "longitude": round(rng.uniform(-180, 180), 4),
        "current": current,
        "hourly": hourly,
        "warnings": rng.sample(SAMPLE_WARNINGS, rng.randint(0, 3)),
    }


@functools.lru_cache(maxsize=None)
def rendered(seed):
    report = random_report(seed)
    return report, load(report)


SEEDS = list(range(7000, 7060))  # 60 seeded cases

# Numbers the page may show that are not response values: the chart scale and
# its ticks (0..500), the documented indicator thresholds 35, 15 and 6 in the
# indicator copy, and the fixed test clock 14:05 in "Fetched at".
FIXED_NUMBERS = {0, 50, 100, 150, 200, 250, 300, 350, 400, 450, 500, 35, 15, 6, 14, 5}
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def own_texts(node):
    return [n["text"] for n in walk(node) if n["text"]]


@pytest.mark.parametrize("seed", SEEDS)
def test_property_every_number_shown_comes_from_the_response(seed):
    """Feature: frontend-dashboard-polish, data-origin: numbers are API-derived."""
    report, snap = rendered(seed)
    allowed = {float(t) for t in NUMBER.findall(json.dumps(report))}
    allowed |= {float(x) for x in FIXED_NUMBERS}
    numeric = [h for h in report["hourly"] if h["aqi"] is not None]
    allowed.add(float(len(numeric)))  # "chart with N readings" in the chart title
    shown = {float(t) for text in own_texts(snap["results"]) for t in NUMBER.findall(text)}
    shown |= {float(t) for text in own_texts(snap["lastUpdated"]) for t in NUMBER.findall(text)}
    assert shown <= allowed, sorted(shown - allowed)


@pytest.mark.parametrize("seed", SEEDS)
def test_property_chart_matches_hourly_data(seed):
    """Feature: frontend-dashboard-polish, chart: points, gaps, marker, callouts."""
    report, snap = rendered(seed)
    results = snap["results"]
    hourly = report["hourly"]
    indexed = [(i, h) for i, h in enumerate(hourly) if h["aqi"] is not None]
    pts = points(snap)
    assert len(pts) == len(indexed)
    if not indexed:
        assert not by_class(results, "chart")
        return

    def hlabel(t):
        return "n/a" if t is None else t[11:16]

    cur = report["current"]
    now_index = next((i for i, h in enumerate(hourly)
                      if cur is not None and cur["time"] is not None and h["time"] == cur["time"]), -1)
    expected = []
    for i, h in indexed:
        text = f"{hlabel(h['time'])}, AQI {h['aqi']}, {h['aqi_category']}"
        expected.append(text + (" (current hour)" if i == now_index else ""))
    assert [p["attrs"]["aria-label"] for p in pts] == expected

    runs, prev = 0, False
    for h in hourly:
        has = h["aqi"] is not None
        runs += has and not prev
        prev = has
    assert len(by_class(results, "chart-line")) == runs
    assert len(by_class(results, "chart-now")) == (1 if any(i == now_index for i, _ in indexed) else 0)

    best = min(indexed, key=lambda p: p[1]["aqi"])  # min/max return the first of equal values
    worst = max(indexed, key=lambda p: p[1]["aqi"])
    if best[1]["aqi"] == worst[1]["aqi"]:
        assert [text_of(c) for c in by_class(results, "callout")] == [
            f"AQI is the same across the available hours: {best[1]['aqi']}."]
    else:
        def point_text(h):
            return f"{hlabel(h['time'])}, AQI {h['aqi']}, {h['aqi_category']}"
        assert text_of(first(results, "callout-best")) == "Best hour: " + point_text(best[1])
        assert text_of(first(results, "callout-worst")) == "Worst hour: " + point_text(worst[1])


# ------------------------------------------------------------ safe rendering

def test_hostile_api_text_is_rendered_as_text_only():
    payloads = ["<img src=x onerror=alert(1)>", "<script>alert(2)</script>", "<b onclick=x()>bold</b>"]
    report = make_report([90] * 24, recs=payloads, warnings=payloads, aqi_category="<svg onload=1>")
    report["hourly"][3]["aqi_category"] = payloads[0]
    snap = load(report)
    tags = {n["tag"] for n in walk(snap["results"])}
    assert not tags & {"img", "script", "b", "iframe"}
    for n in walk(snap["results"]):
        assert not any(name.lower().startswith("on") for name in n["attrs"]), n["attrs"]
    text = text_of(snap["results"])
    for payload in payloads:
        assert payload in text
    assert first(snap["results"], "aqi-category")["textContent"] == "Unknown"
    assert "<" not in json.dumps(first(snap["results"], "gauge", "svg")["attrs"])


def test_app_source_has_no_forbidden_sinks():
    source = (FRONTEND / "app.js").read_text(encoding="utf-8")
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert sink not in source, sink
