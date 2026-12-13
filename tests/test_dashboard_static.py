"""Static checks for the dashboard frontend files (no browser needed)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
INDEX = (FRONTEND / "index.html").read_text(encoding="utf-8")
APP_JS = (FRONTEND / "app.js").read_text(encoding="utf-8")
STYLES = (FRONTEND / "styles.css").read_text(encoding="utf-8")
CONFIG_JS = (FRONTEND / "config.js").read_text(encoding="utf-8")

DISCLAIMER = (
    "Environmental guidance is generated using predefined rules and available "
    "environmental data. It is informational and not medical advice."
)
PRODUCTION_URL = "https://silent-signals-api-hlze.onrender.com"
EXPECTED_PRESETS = {
    "Delhi": ("28.6139", "77.2090"),
    "Mumbai": ("19.0760", "72.8777"),
    "Bengaluru": ("12.9716", "77.5946"),
    "Berlin": ("52.5200", "13.4050"),
}


def _text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


# ---------- HTML structure ----------

def test_lang_and_viewport():
    assert re.search(r"<html[^>]*\blang=\"en\"", INDEX)
    assert re.search(r"<meta[^>]*name=\"viewport\"[^>]*width=device-width", INDEX)


def test_exactly_one_h1():
    assert len(re.findall(r"<h1[\s>]", INDEX, flags=re.IGNORECASE)) == 1


def test_landmarks_present():
    for tag in ("header", "main", "footer"):
        assert len(re.findall(r"<%s[\s>]" % tag, INDEX)) == 1, tag


def test_skip_link_targets_main():
    assert re.search(r"<a[^>]*class=\"skip-link\"[^>]*href=\"#main\"", INDEX)
    assert re.search(r"<main[^>]*id=\"main\"", INDEX)


def test_every_input_has_label():
    inputs = re.findall(r"<input\b[^>]*>", INDEX)
    assert inputs
    for tag in inputs:
        match = re.search(r"\bid=\"([^\"]+)\"", tag)
        assert match, tag
        assert re.search(r"<label[^>]*\bfor=\"%s\"" % re.escape(match.group(1)), INDEX), tag


def test_disclaimer_and_tagline_exact():
    assert DISCLAIMER in " ".join(INDEX.split())
    assert "Know when to step outside." in _text(INDEX)


# ---------- Preset cities ----------

def test_preset_cities_exact_coordinates():
    block = re.search(r"var PRESET_CITIES = \[(.*?)\];", APP_JS, flags=re.DOTALL)
    assert block, "PRESET_CITIES not found in app.js"
    found = {
        m.group(1): (m.group(2), m.group(3))
        for m in re.finditer(
            r"name:\s*\"([^\"]+)\",\s*latitude:\s*\"([^\"]+)\",\s*longitude:\s*\"([^\"]+)\"",
            block.group(1),
        )
    }
    assert found == EXPECTED_PRESETS


# ---------- No external resources / unsafe sinks ----------

@pytest.mark.parametrize("name,text", [("index.html", INDEX), ("app.js", APP_JS), ("styles.css", STYLES)])
def test_no_external_urls(name, text):
    if name == "app.js":
        text = text.replace(
            "https://geocoding-api.open-meteo.com/v1/search",
            "",
        )

    assert not re.search(
        r"https?://", text, flags=re.IGNORECASE
    ), name

    hosts = re.findall(
        r"(?<![\w:])//([a-z0-9.-]+\.[a-z]{2,})",
        text,
        flags=re.IGNORECASE,
    )

    assert [h for h in hosts if h != "www.w3.org"] == [], name

def test_css_has_no_import_or_remote_url():
    assert "@import" not in STYLES
    assert not re.search(r"url\(\s*['\"]?\s*(https?:|//)", STYLES, flags=re.IGNORECASE)


def test_config_only_holds_production_api_url():
    assert PRODUCTION_URL in CONFIG_JS
    code = "\n".join(l for l in CONFIG_JS.splitlines() if not l.lstrip().startswith("//"))
    assert re.findall(r"https?://[^\s\"']+", code) == [PRODUCTION_URL]


@pytest.mark.parametrize("sink", ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"])
def test_no_forbidden_dom_sinks(sink):
    assert sink not in APP_JS


def test_no_console_calls():
    assert "console." not in APP_JS


def test_no_bom_in_frontend_files_or_this_test():
    paths = list(FRONTEND.glob("*")) + [Path(__file__)]
    assert paths
    for path in paths:
        assert not path.read_bytes().startswith(b"\xef\xbb\xbf"), path.name


# ---------- CSS rules ----------

def test_reduced_motion_block_present():
    block = re.search(r"@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{(.*)", STYLES, flags=re.DOTALL)
    assert block
    assert "animation: none" in block.group(1)
    assert "transition: none" in block.group(1)


def test_focus_visible_present():
    assert ":focus-visible" in STYLES
    assert re.search(r":focus-visible[^{]*\{[^}]*outline:\s*3px", STYLES)


def test_min_touch_target_rule():
    rule = re.search(r"(?m)^button\s*\{([^}]*)\}", STYLES)
    assert rule
    assert re.search(r"min-height:\s*2\.75rem", rule.group(1))
    assert re.search(r"min-width:\s*2\.75rem", rule.group(1))
    assert re.search(r"(?m)^input\s*\{[^}]*min-height:\s*2\.75rem", STYLES)


# ---------- Contrast ----------

def _variables():
    root = re.search(r":root\s*\{(.*?)\n\}", STYLES, flags=re.DOTALL).group(1)
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;", root))


def _luminance(hex_colour):
    channels = []
    for i in (1, 3, 5):
        c = int(hex_colour[i:i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _ratio(a, b):
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_css_variables_parse():
    variables = _variables()
    for name in ("bg", "surface", "surface-2", "text", "muted", "primary", "primary-ink"):
        assert name in variables


def test_text_colour_pairs_meet_wcag_aa():
    v = _variables()
    pairs = []
    backgrounds = ["bg", "surface", "surface-2"]
    foregrounds = [
        "text", "muted", "primary", "teal", "cyan", "warn", "danger", "focus",
        "aqi-good", "aqi-moderate", "aqi-usg", "aqi-unhealthy",
        "aqi-very-unhealthy", "aqi-hazardous", "aqi-unknown",
    ]
    for fg in foregrounds:
        for bg in backgrounds:
            pairs.append((fg, bg))
    pairs += [
        ("primary-ink", "primary"),
        ("primary-ink", "teal"),
        ("warn", "warn-bg"),
        ("danger", "danger-bg"),
    ]
    failures = []
    for fg, bg in pairs:
        ratio = _ratio(v[fg], v[bg])
        if ratio < 4.5:
            failures.append("%s on %s = %.2f" % (fg, bg, ratio))
    assert not failures, failures


def test_control_border_meets_non_text_contrast():
    v = _variables()
    assert _ratio(v["control-border"], v["bg"]) >= 3.0
    assert _ratio(v["control-border"], v["surface"]) >= 3.0


# ---------- Syntax ----------

@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_app_js_passes_node_check():
    result = subprocess.run(
        [shutil.which("node"), "--check", str(FRONTEND / "app.js")],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
