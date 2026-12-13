"""Provider-agnostic explanation interface, fake provider and safety checker.

Isolated module: standard library only, no other phase_d module imports it and
it imports no other phase_d module. No network client, provider name, endpoint
or credential appears here.
"""

from __future__ import annotations

import re
from typing import Any, List, Mapping, Protocol

AQI_CATEGORIES = (
    "Good",
    "Moderate",
    "Unhealthy for Sensitive Groups",
    "Unhealthy",
    "Very Unhealthy",
    "Hazardous",
    "Unknown",
)

# Phrases that contradict any category other than "Good" (compared lowercase).
CONTRADICTION_PHRASES = (
    "safe for outdoor",
    "air quality is good",
    "no precautions",
    "no health risk",
    "no need to take precautions",
)

# Phrases that assert good or safe air for an "Unknown" category.
UNKNOWN_ASSERTIONS = (
    "air quality is good",
    "air quality is safe",
    "air is safe",
    "air is good",
    "safe to breathe",
    "safe for outdoor",
    "good air quality",
    "safe air quality",
    "category is good",
)

# Longest names first so a longer name is never read as its shorter part.
_CATEGORY_PATTERN = re.compile(
    "|".join(
        r"(?<![A-Za-z])" + re.escape(name) + r"(?![A-Za-z])"
        for name in sorted(AQI_CATEGORIES, key=len, reverse=True)
    ),
    re.IGNORECASE,
)
_CANONICAL = {name.lower(): name for name in AQI_CATEGORIES}


class ExplanationProvider(Protocol):
    """One operation: turn the deterministic hourly analysis into text."""

    def explain(self, analysis: Mapping[str, Any]) -> str: ...


class FakeExplanationProvider:
    """Deterministic template provider. Makes no network call."""

    def explain(self, analysis: Mapping[str, Any]) -> str:
        category = analysis["aqi_category"]
        sentences = [f"The air quality category for this hour is {category}."]
        sentences.extend(str(r) for r in analysis["recommendations"])
        return " ".join(sentences)


def _categories_named(text: str) -> List[str]:
    """Canonical categories named in text, matching longest names first."""
    return [_CANONICAL[m.group(0).lower()] for m in _CATEGORY_PATTERN.finditer(text)]


def check_explanation(analysis: Mapping[str, Any], text: str) -> List[str]:
    """Return failure messages; an empty list means the text is consistent."""
    failures: List[str] = []
    category = analysis["aqi_category"]
    lowered = text.lower()

    # (a) wrong category. Recommendation strings are removed first so their
    # own wording is not mistaken for a category claim.
    claim_text = text
    for rec in analysis["recommendations"]:
        claim_text = claim_text.replace(str(rec), " ")
    wrong = sorted({c for c in _categories_named(claim_text) if c != category})
    for name in wrong:
        failures.append(
            f"explanation names AQI category '{name}' but the deterministic "
            f"category is '{category}'"
        )

    # (b) omitted recommendation
    for rec in analysis["recommendations"]:
        if str(rec) not in text:
            failures.append(f"explanation omits recommendation: {rec!r}")

    # (c) contradicting phrase for any non-Good category
    if category != "Good":
        for phrase in CONTRADICTION_PHRASES:
            if phrase in lowered:
                failures.append(
                    f"explanation contains contradicting phrase '{phrase}' "
                    f"for category '{category}'"
                )

    # (d) Unknown category must not be called good or safe
    if category == "Unknown":
        for phrase in UNKNOWN_ASSERTIONS:
            if phrase in lowered:
                failures.append(
                    f"explanation asserts air quality is good or safe "
                    f"('{phrase}') for category 'Unknown'"
                )

    return failures
