"""Tests for app/models.py: the report contract."""

import copy
import typing
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import data_fetcher
from app.errors import FetchTimeoutError
from app.models import ErrorDetail, ErrorResponse, EnvironmentReport, HourlyAnalysis
from app.pipeline import get_environment_report
from app.recommendations import AQI_RECOMMENDATIONS

APP_DIR = Path(__file__).resolve().parent.parent / "app"
NOW = datetime(2026, 12, 11, 10, 30, tzinfo=timezone.utc)
TIMES = ["2026-12-11T04:00", "2026-12-11T05:00", "2026-12-11T11:00"]
AIR = {
    "utc_offset_seconds": 3600,
    "hourly": {"time": TIMES, "us_aqi": [10, 60, 160]},
}
WEATHER = {
    "utc_offset_seconds": 3600,
    "hourly": {
        "time": TIMES,
        "temperature_2m": [20, 36, 10],
        "uv_index": [1, 2, 7],
    },
}


def hour(**overrides):
    data = {
        "time": "2026-12-11T11:00",
        "aqi": 42.0,
        "aqi_category": "Good",
        "temperature": 8.5,
        "uv_index": 0.0,
        "recommendations": ["Air quality is good for outdoor activities."],
    }
    data.update(overrides)
    return data


def report(**overrides):
    data = {
        "latitude": 52.52,
        "longitude": 13.41,
        "current": hour(),
        "hourly": [hour()],
        "warnings": [],
    }
    data.update(overrides)
    return data


def fake_fetchers(monkeypatch, air, weather):
    def make(result):
        def fake(lat, lon):
            if isinstance(result, BaseException):
                raise result
            return result

        return fake

    monkeypatch.setattr(data_fetcher, "fetch_air_quality", make(air))
    monkeypatch.setattr(data_fetcher, "fetch_weather", make(weather))


def test_valid_full_report():
    parsed = EnvironmentReport.model_validate(report())
    assert parsed.current.aqi_category == "Good"
    assert len(parsed.hourly) == 1


def test_report_with_no_current_and_empty_hourly():
    parsed = EnvironmentReport.model_validate(report(current=None, hourly=[]))
    assert parsed.current is None
    assert parsed.hourly == []


def test_partial_failure_shaped_report():
    data = report(
        current=hour(aqi=None, aqi_category="Unknown", time=None),
        warnings=["air_quality unavailable: FetchTimeoutError"],
    )
    parsed = EnvironmentReport.model_validate(data)
    assert parsed.model_dump() == data


def test_real_full_report_validates_and_round_trips(monkeypatch):
    fake_fetchers(monkeypatch, copy.deepcopy(AIR), copy.deepcopy(WEATHER))
    real = get_environment_report(10, 20, now=NOW)
    assert real["current"] is not None
    assert EnvironmentReport.model_validate(real).model_dump() == real


def test_real_one_source_failed_report_validates_and_round_trips(monkeypatch):
    fake_fetchers(monkeypatch, FetchTimeoutError("slow"), copy.deepcopy(WEATHER))
    real = get_environment_report(10, 20, now=NOW)
    assert real["warnings"]
    assert EnvironmentReport.model_validate(real).model_dump() == real


@pytest.mark.parametrize("missing", ["latitude", "longitude", "current", "hourly", "warnings"])
def test_missing_report_field_rejected(missing):
    data = report()
    del data[missing]
    with pytest.raises(ValidationError):
        EnvironmentReport.model_validate(data)


@pytest.mark.parametrize(
    "field",
    ["time", "aqi", "aqi_category", "temperature", "uv_index", "recommendations"],
)
def test_missing_hourly_field_rejected(field):
    data = hour()
    del data[field]
    with pytest.raises(ValidationError):
        HourlyAnalysis.model_validate(data)


def test_wrong_type_rejected():
    with pytest.raises(ValidationError):
        HourlyAnalysis.model_validate(hour(aqi="x"))


def test_extra_field_rejected_at_both_levels():
    with pytest.raises(ValidationError):
        EnvironmentReport.model_validate(report(extra=1))
    with pytest.raises(ValidationError):
        EnvironmentReport.model_validate(report(current=hour(extra=1)))


def test_unknown_category_rejected():
    with pytest.raises(ValidationError):
        HourlyAnalysis.model_validate(hour(aqi_category="Great"))


def test_categories_match_recommendations():
    annotation = HourlyAnalysis.model_fields["aqi_category"].annotation
    assert set(typing.get_args(annotation)) == set(AQI_RECOMMENDATIONS)


CORE_FILES = [
    "classifier.py",
    "recommendations.py",
    "environment_engine.py",
    "data_processor.py",
    "validation.py",
    "pipeline.py",
    "constants.py",
    "errors.py",
]


@pytest.mark.parametrize("name", CORE_FILES)
def test_core_module_does_not_use_models_or_web_libs(name):
    source = (APP_DIR / name).read_text(encoding="utf-8")
    for forbidden in ("pydantic", "app.models", "fastapi"):
        assert forbidden not in source


def test_models_module_does_not_use_fastapi():
    assert "fastapi" not in (APP_DIR / "models.py").read_text(encoding="utf-8")


def error_body(**overrides):
    data = {"error": {"code": "invalid_input", "message": "Bad latitude."}}
    data.update(overrides)
    return data


def test_valid_error_response_round_trips():
    data = error_body()
    parsed = ErrorResponse.model_validate(data)
    assert parsed.error.code == "invalid_input"
    assert parsed.model_dump() == data


@pytest.mark.parametrize("missing", ["code", "message"])
def test_error_detail_missing_field_rejected(missing):
    inner = {"code": "x", "message": "y"}
    del inner[missing]
    with pytest.raises(ValidationError):
        ErrorResponse.model_validate({"error": inner})


def test_error_response_missing_error_rejected():
    with pytest.raises(ValidationError):
        ErrorResponse.model_validate({})


def test_error_extra_field_rejected_at_both_levels():
    with pytest.raises(ValidationError):
        ErrorResponse.model_validate(error_body(extra=1))
    with pytest.raises(ValidationError):
        ErrorResponse.model_validate(
            {"error": {"code": "x", "message": "y", "extra": 1}}
        )


@pytest.mark.parametrize("bad", [None, 5])
def test_error_code_wrong_type_rejected(bad):
    # Pydantic v2 does not coerce int to str in lax mode.
    with pytest.raises(ValidationError):
        ErrorDetail.model_validate({"code": bad, "message": "y"})
