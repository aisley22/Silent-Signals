"""Static-text checks for the frontend files (Requirement 5.16)."""

import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
INDEX = (FRONTEND / "index.html").read_text(encoding="utf-8")
APP_JS = (FRONTEND / "app.js").read_text(encoding="utf-8")


def test_html_has_lang_attribute():
    assert re.search(r"<html[^>]*\blang=\"[a-zA-Z-]+\"", INDEX)


def test_html_has_viewport_meta():
    assert re.search(r"<meta[^>]*name=\"viewport\"[^>]*width=device-width", INDEX)


def test_html_has_exactly_one_h1():
    assert len(re.findall(r"<h1[\s>]", INDEX, flags=re.IGNORECASE)) == 1


def test_html_has_rule_based_and_open_meteo_note():
    text = " ".join(INDEX.split()).lower()
    assert "rule-based" in text
    assert "open-meteo" in text


def test_app_js_avoids_html_injection_apis():
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert forbidden not in APP_JS, forbidden
