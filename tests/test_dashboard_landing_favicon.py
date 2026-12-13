"""Landing visibility and favicon tests (fix-up under task 8.1).

shouldShowLanding(childClassNames) in frontend/app.js is the pure condition used
by the landing transition in app.js. The fake DOM in tests/dashboard_harness.js
has no MutationObserver, so the transition itself is not observable there. These
tests instead (a) check the pure condition with seeded cases and (b) render real
states through the harness and apply the condition to the actual top-level
classes of #results.

A rendered report always has a top-level "hero" section, also when current is
null or hourly is empty, so those reports hide the landing.

Feature: frontend-dashboard-polish
"""
import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

HERE = Path(__file__).parent
FRONTEND = HERE.parent / "frontend"
HARNESS = HERE / "dashboard_harness.js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node executable not found on PATH")

COORDS = [{"op": "set", "target": "latitude", "value": "52.52"},
          {"op": "set", "target": "longitude", "value": "13.41"}]
SUBMIT = {"op": "submit"}


def _run(payload):
    proc = subprocess.run([NODE, str(HARNESS)], input=json.dumps(payload),
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert proc.returncode in (0, 2), proc.stderr
    return json.loads(proc.stdout)


def show_landing(class_names):
    out = _run({"mode": "pure", "calls": [{"fn": "shouldShowLanding", "args": [class_names]}]})
    assert "error" not in out["results"][0], out
    return out["results"][0]["result"]


def results_classes(steps, responses=(), inputs=None):
    scenario = {"mode": "app", "steps": steps, "responses": list(responses)}
    if inputs is not None:
        scenario["inputs"] = inputs
    snap = _run(scenario)
    assert snap.get("listenerErrors") == []
    return [c["className"] for c in snap["results"]["children"]]


def hour(h):
    return {"time": f"2026-12-13T{h:02d}:00", "aqi": 40 + h, "aqi_category": "Good",
            "temperature": 20.0, "uv_index": 1.0, "recommendations": ["Enjoy."]}


def report(current=True, hourly=True):
    hours = [hour(h) for h in range(24)] if hourly else []
    return {"latitude": 52.52, "longitude": 13.41,
            "current": hour(14) if current else None, "hourly": hours, "warnings": []}


# ------------------------------------------------------------- pure condition
@needs_node
@pytest.mark.parametrize("classes,expected", [
    ([], True),
    (["empty landing placeholder"], True),
    (["loading"], True),
    (["error"], True),
    (["hero aqi-good"], False),
    (["hero aqi-unknown"], False),
    (["location-line", "hero aqi-moderate", "metrics"], False),
    (["heroic"], True),
])
def test_should_show_landing_pure(classes, expected):
    assert show_landing(classes) is expected


# ------------------------------------------------- real states via the harness
@needs_node
def test_initial_placeholder_shows_landing():
    assert show_landing(results_classes([])) is True


@needs_node
def test_loading_shows_landing():
    classes = results_classes(COORDS + [SUBMIT], [{"manual": True}])
    assert classes == ["loading"]
    assert show_landing(classes) is True


@needs_node
def test_validation_error_shows_landing():
    classes = results_classes([{"op": "set", "target": "latitude", "value": "95"},
                               {"op": "set", "target": "longitude", "value": "0"}, SUBMIT])
    assert classes == ["error"]
    assert show_landing(classes) is True


@needs_node
def test_request_failure_shows_landing():
    classes = results_classes(COORDS + [SUBMIT], [{"throws": True}])
    assert "error" in classes
    assert show_landing(classes) is True


@needs_node
@pytest.mark.parametrize("kwargs", [{}, {"current": False}, {"hourly": False},
                                    {"current": False, "hourly": False}])
def test_rendered_report_hides_landing(kwargs):
    classes = results_classes(COORDS + [SUBMIT], [{"status": 200, "body": report(**kwargs)}])
    assert any("hero" in c.split() for c in classes), classes
    assert show_landing(classes) is False


@needs_node
def test_error_after_report_shows_landing_again():
    classes = results_classes(
        COORDS + [SUBMIT, {"op": "type", "target": "latitude", "value": "95"}, SUBMIT],
        [{"status": 200, "body": report()}])
    assert classes == ["error"]
    assert show_landing(classes) is True


def test_app_js_uses_the_helper_in_the_landing_transition():
    code = (FRONTEND / "app.js").read_text(encoding="utf-8")
    assert "shouldShowLanding(classNames)" in code
    assert '.querySelector(".empty")' not in code


# -------------------------------------------------------------------- favicon
def test_favicon_is_valid_self_contained_svg():
    path = FRONTEND / "favicon.svg"
    data = path.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf")
    root = ET.fromstring(data)
    assert root.tag == "{http:" + "//www.w3.org/2000/svg}svg"
    text = data.decode("utf-8")
    assert "<script" not in text.lower()
    assert not re.search(r"\bon\w+\s*=", text)
    assert "<image" not in text and "<foreignObject" not in text.replace("foreignobject", "foreignObject")
    assert "url(" not in text and "xlink:href" not in text and "href=" not in text
    # the only absolute URL is the SVG namespace declaration
    urls = re.findall(r"https?://[^\s\"']+", text)
    assert urls == ["http:" + "//www.w3.org/2000/svg"]


def test_index_links_the_favicon_once():
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    tags = re.findall(r"<link[^>]*rel=\"icon\"[^>]*>", html)
    assert len(tags) == 1
    assert 'href="favicon.svg"' in tags[0]
    assert 'type="image/svg+xml"' in tags[0]
    assert html.index(tags[0]) < html.index("</head>")
