"""The narrow-screen scrolling chart container must be keyboard-focusable.

Feature: frontend-dashboard-polish (task 8.2 final review)
"""
import re

from test_dashboard_logic import FRONTEND, coords, first, load, make_report, SUBMIT  # noqa: F401


def test_chart_card_is_focusable_labelled_region():
    snap = load(make_report())
    card = first(snap["results"], "chart-card")
    attrs = card["attrs"]
    assert attrs["tabindex"] == "0"
    assert attrs["role"] == "region"
    assert attrs["aria-label"].strip() != ""
    chart_label = first(card, "chart")["attrs"]["aria-label"]
    assert attrs["aria-label"] != chart_label


def test_chart_card_has_focus_visible_rule_in_narrow_block():
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    match = re.search(r"\.chart-card:focus-visible\s*\{([^}]*)\}", css)
    assert match, "missing .chart-card:focus-visible rule"
    body = match.group(1)
    width = re.search(r"outline:\s*(\d+)px\s+solid", body)
    assert width and int(width.group(1)) >= 3
    assert "outline-offset" in body
