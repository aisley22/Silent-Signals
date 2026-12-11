"""Pydantic models describing the report returned by
app.pipeline.get_environment_report.

This module is the API boundary contract. The core modules keep returning
plain dicts and never import this file; a future API layer uses these models
to validate and document the report. Every field is required and unknown
fields are rejected, so the models and the report must change together.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

# Repeated from the classifier on purpose, so this module imports nothing from
# the core. A test checks that the two lists stay in sync.
AqiCategory = Literal[
    "Good",
    "Moderate",
    "Unhealthy for Sensitive Groups",
    "Unhealthy",
    "Very Unhealthy",
    "Hazardous",
    "Unknown",
]


class HourlyAnalysis(BaseModel):
    """Analysis of one hour."""

    model_config = ConfigDict(extra="forbid")

    time: str | None
    aqi: float | None
    aqi_category: AqiCategory
    temperature: float | None
    uv_index: float | None
    recommendations: list[str]


class EnvironmentReport(BaseModel):
    """Full report for one location."""

    model_config = ConfigDict(extra="forbid")

    latitude: float
    longitude: float
    current: HourlyAnalysis | None
    hourly: list[HourlyAnalysis]
    warnings: list[str]


class ErrorDetail(BaseModel):
    """Inner part of the API error body: a machine code and a message."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str


class ErrorResponse(BaseModel):
    """API error body: {"error": {"code": ..., "message": ...}}."""

    model_config = ConfigDict(extra="forbid")

    error: ErrorDetail
