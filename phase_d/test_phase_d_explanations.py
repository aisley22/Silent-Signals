"""Tests for the provider-agnostic explanation module (Requirements 14, 15.5)."""

import re
from pathlib import Path

import pytest

from app.classifier import classify_aqi
from app.recommendations import get_recommendations
from app.validation import validate_aqi, validate_temperature, validate_uv
from phase_d.explanations import (
    AQI_CATEGORIES,
    FakeExplanationProvider,
    check_explanation,
)

SOURCE = Path(__file__).with_name("explanations.py")

# (us_aqi, expected category, temperature, uv)
CASES = [
    (25, "Good", 20, 2),
    (75, "Moderate", 20, 2),
    (125, "Unhealthy for Sensitive Groups", 20, 2),
    (175, "Unhealthy", 20, 2),
    (250, "Very Unhealthy", 20, 2),
    (350, "Hazardous", 20, 2),
    (None, "Unknown", 20, 2),
    (75, "Moderate", 40, 2),  # hot
    (75, "Moderate", 20, 8),  # high UV
    (25, "Good", 40, 8),
    (None, "Unknown", 40, 8),
]


def analysis_for(aqi, temperature=20, uv=2):
    aqi = validate_aqi(aqi)
    temperature = validate_temperature(temperature)
    uv = validate_uv(uv)
    return {
        "time": "2025-01-01T00:00",
        "aqi": aqi,
        "aqi_category": classify_aqi(aqi),
        "temperature": temperature,
        "uv_index": uv,
        "recommendations": get_recommendations(aqi, temperature, uv),
    }


def test_cases_cover_all_seven_categories():
    covered = {analysis_for(a, t, u)["aqi_category"] for a, _, t, u in CASES}
    assert covered == set(AQI_CATEGORIES)
    assert len(AQI_CATEGORIES) == 7


@pytest.mark.parametrize("aqi,category,temperature,uv", CASES)
def test_fake_provider_passes_checker(aqi, category, temperature, uv):
    analysis = analysis_for(aqi, temperature, uv)
    assert analysis["aqi_category"] == category
    text = FakeExplanationProvider().explain(analysis)
    assert check_explanation(analysis, text) == []
    for rec in analysis["recommendations"]:
        assert rec in text


def test_hot_and_high_uv_recommendations_are_present():
    analysis = analysis_for(75, 40, 8)
    assert len(analysis["recommendations"]) == 3
    text = FakeExplanationProvider().explain(analysis)
    assert "Stay hydrated" in text
    assert "sun protection" in text
    assert check_explanation(analysis, text) == []


def test_wrong_category_fails_with_specific_message():
    analysis = analysis_for(175)
    text = FakeExplanationProvider().explain(analysis).replace(
        "category for this hour is Unhealthy.",
        "category for this hour is Hazardous.",
    )
    assert check_explanation(analysis, text) == [
        "explanation names AQI category 'Hazardous' but the deterministic "
        "category is 'Unhealthy'"
    ]


def test_omitted_recommendation_fails_with_specific_message():
    analysis = analysis_for(75, 40, 8)
    omitted = analysis["recommendations"][-1]
    text = FakeExplanationProvider().explain(analysis).replace(omitted, "")
    assert check_explanation(analysis, text) == [
        f"explanation omits recommendation: {omitted!r}"
    ]


def test_contradicting_phrase_fails_for_non_good_category():
    analysis = analysis_for(175)
    text = FakeExplanationProvider().explain(analysis) + " It is safe for outdoor play."
    assert check_explanation(analysis, text) == [
        "explanation contains contradicting phrase 'safe for outdoor' "
        "for category 'Unhealthy'"
    ]


def test_contradicting_phrase_is_allowed_for_good_category():
    analysis = analysis_for(25)
    text = FakeExplanationProvider().explain(analysis) + " It is safe for outdoor play."
    assert check_explanation(analysis, text) == []


def test_unknown_asserting_good_air_fails():
    analysis = analysis_for(None)
    text = FakeExplanationProvider().explain(analysis) + " The air is safe today."
    assert check_explanation(analysis, text) == [
        "explanation asserts air quality is good or safe ('air is safe') "
        "for category 'Unknown'"
    ]


def test_unknown_with_good_category_claim_fails():
    analysis = analysis_for(None)
    text = FakeExplanationProvider().explain(analysis) + " The air quality is good."
    failures = check_explanation(analysis, text)
    assert (
        "explanation asserts air quality is good or safe ('air quality is good') "
        "for category 'Unknown'"
    ) in failures
    assert (
        "explanation names AQI category 'Good' but the deterministic "
        "category is 'Unknown'"
    ) in failures


def test_sensitive_groups_is_not_read_as_unhealthy():
    analysis = analysis_for(125)
    text = FakeExplanationProvider().explain(analysis)
    assert "Unhealthy for Sensitive Groups" in text
    assert check_explanation(analysis, text) == []

    # Reverse direction: an Unhealthy analysis given the longer name is wrong,
    # and only the longer name is reported.
    unhealthy = analysis_for(175)
    wrong = FakeExplanationProvider().explain(unhealthy).replace(
        "is Unhealthy.", "is Unhealthy for Sensitive Groups."
    )
    assert check_explanation(unhealthy, wrong) == [
        "explanation names AQI category 'Unhealthy for Sensitive Groups' but "
        "the deterministic category is 'Unhealthy'"
    ]


def test_very_unhealthy_is_not_read_as_unhealthy():
    analysis = analysis_for(250)
    text = FakeExplanationProvider().explain(analysis)
    assert "Very Unhealthy" in text
    assert check_explanation(analysis, text) == []

    unhealthy = analysis_for(175)
    wrong = FakeExplanationProvider().explain(unhealthy).replace(
        "is Unhealthy.", "is Very Unhealthy."
    )
    assert check_explanation(unhealthy, wrong) == [
        "explanation names AQI category 'Very Unhealthy' but the "
        "deterministic category is 'Unhealthy'"
    ]


def test_source_has_no_url_provider_secret_or_network_client():
    source = SOURCE.read_text(encoding="utf-8")
    lowered = source.lower()
    assert "http" not in lowered
    for name in ("adaption", "openai", "anthropic", "gemini", "cohere", "mistral"):
        assert name not in lowered, name
    for word in ("api_key", "apikey", "secret", "token", "password"):
        assert word not in lowered, word
    # "key" as a word or name part, but not the `key=` sort argument.
    assert "key" not in lowered.replace("key=len", "")
    imports = re.findall(r"^\s*(?:from|import)\s+([\w.]+)", source, re.MULTILINE)
    network = {
        "requests", "httpx", "urllib", "urllib3", "http", "socket",
        "aiohttp", "ssl", "ftplib", "smtplib", "websockets", "openai",
        "anthropic",
    }
    assert not [m for m in imports if m.split(".")[0] in network], imports
