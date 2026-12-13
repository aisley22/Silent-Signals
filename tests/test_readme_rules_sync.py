"""Keep the thresholds stated in README.md in sync with the code.

The thresholds in app/classifier.py and app/recommendations.py are literals
inside the functions, so they cannot be imported. The README values are parsed
and checked against the observable behavior of the functions at and around each
boundary. The validity ranges are imported from app/validation.py.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.classifier import classify_aqi
from app.recommendations import AQI_RECOMMENDATIONS, get_recommendations
from app.validation import AQI_RANGE, TEMPERATURE_RANGE, UV_RANGE

README = Path(__file__).resolve().parent.parent / "README.md"

_NUM = r"-?\d+(?:\.\d+)?"


@pytest.fixture(scope="module")
def readme_text() -> str:
    return README.read_text(encoding="utf-8")


def _methodology(text: str) -> str:
    match = re.search(r"^## Methodology\s*$(.*?)(?=^## )", text, re.M | re.S)
    assert match, "README.md has no '## Methodology' section"
    return match.group(1)


def _aqi_table(section: str) -> list[tuple[float | None, float | None, str]]:
    """Rows as (low, high, category); high is None for 'above N' (low = N)."""
    rows = []
    for line in section.splitlines():
        m = re.match(rf"\|\s*({_NUM})\s+to\s+({_NUM})\s*\|\s*([^|]+?)\s*\|", line)
        if m:
            rows.append((float(m.group(1)), float(m.group(2)), m.group(3)))
            continue
        m = re.match(rf"\|\s*above\s+({_NUM})\s*\|\s*([^|]+?)\s*\|", line)
        if m:
            rows.append((float(m.group(1)), None, m.group(2)))
    return rows


def test_readme_aqi_table_matches_classifier(readme_text):
    rows = _aqi_table(_methodology(readme_text))
    assert len(rows) == 6, f"expected 6 AQI rows in README, parsed {rows}"

    for low, high, category in rows:
        if high is None:
            # "above N": N itself still belongs to the previous category.
            assert classify_aqi(low) != category, (low, category)
            assert classify_aqi(low + 0.5) == category, (low, category)
            assert classify_aqi(AQI_RANGE[1]) == category
        else:
            assert classify_aqi(low) == category, (low, category)
            assert classify_aqi(high) == category, (high, category)

    # Ranges are contiguous: each row starts one above the previous end
    # (README uses whole numbers), and the first row starts at the valid minimum.
    assert rows[0][0] == AQI_RANGE[0]
    for prev, cur in zip(rows, rows[1:]):
        expected = prev[1] + 1 if cur[1] is not None else prev[1]
        assert cur[0] == expected


def test_readme_aqi_categories_all_have_recommendations(readme_text):
    categories = {row[2] for row in _aqi_table(_methodology(readme_text))}
    assert categories | {"Unknown"} == set(AQI_RECOMMENDATIONS)


def test_readme_aqi_comparisons_match_table(readme_text):
    section = _methodology(readme_text)
    m = re.search(r"The comparisons in the code are (.+?)\.\s", section)
    assert m, "README does not list the code comparisons"
    stated = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", m.group(1))]
    upper_bounds = [row[1] for row in _aqi_table(section) if row[1] is not None]
    assert stated == upper_bounds


def _bullet_threshold(section: str, subject: str, phrase: str) -> float:
    m = re.search(rf"{subject}\s+of\s+({_NUM})\s+or\s+{phrase}", section)
    assert m, f"README has no '{subject} of N or {phrase}' bullet"
    return float(m.group(1))


def _temperature_messages(value):
    return get_recommendations(25, value, 3)[1:]


def _uv_messages(value):
    return get_recommendations(25, 20, value)[1:]


def test_readme_temperature_thresholds_match_recommendations(readme_text):
    section = _methodology(readme_text)
    hot = _bullet_threshold(section, "temperature", "more")
    cold = _bullet_threshold(section, "temperature", "less")

    hot_msg = re.search(r'temperature of [\d.]+ or more: "([^"]+)"', section).group(1)
    cold_msg = re.search(r'temperature of [\d.]+ or less: "([^"]+)"', section).group(1)

    # get_recommendations(25, t, 3): UV 3 adds no message, so [1:] is temperature only.
    assert _temperature_messages(hot) == [hot_msg]
    assert _temperature_messages(hot - 0.1) == []
    assert _temperature_messages(cold) == [cold_msg]
    assert _temperature_messages(cold + 0.1) == []

    mid = re.search(rf"between ({_NUM}) and ({_NUM}) \(exclusive\)", section)
    assert mid, "README does not state the no-message temperature band"
    assert (float(mid.group(1)), float(mid.group(2))) == (cold, hot)


def test_readme_uv_threshold_matches_recommendations(readme_text):
    section = _methodology(readme_text)
    threshold = _bullet_threshold(section, "UV index", "more")
    message = re.search(r'UV index of [\d.]+ or more: "([^"]+)"', section).group(1)

    assert _uv_messages(threshold) == [message]
    assert _uv_messages(threshold - 0.1) == []

    below = re.search(rf"below ({_NUM}): no UV message", section)
    assert below, "README does not state the no-message UV band"
    assert float(below.group(1)) == threshold


def test_readme_unavailable_messages_match_recommendations(readme_text):
    section = _methodology(readme_text)
    temp_msg = re.search(
        r'temperature missing or invalid: "([^"]+)"', section
    ).group(1)
    uv_msg = re.search(r'UV index missing or invalid: "([^"]+)"', section).group(1)
    recs = get_recommendations(25, None, None)
    assert recs[1:] == [temp_msg, uv_msg]


def test_readme_validity_ranges_match_validation(readme_text):
    section = _methodology(readme_text)
    aqi = re.search(rf"finite number from ({_NUM}) to ({_NUM})", section)
    assert aqi, "README does not state the AQI validity range"
    assert (float(aqi.group(1)), float(aqi.group(2))) == AQI_RANGE

    ranges = re.search(
        rf"valid temperature readings are ({_NUM}) to ({_NUM}) degrees Celsius "
        rf"and valid UV readings are ({_NUM}) to ({_NUM})",
        section,
        re.I,
    )
    assert ranges, "README does not state the temperature/UV validity ranges"
    nums = tuple(float(g) for g in ranges.groups())
    assert nums == (*TEMPERATURE_RANGE, *UV_RANGE)
