"""Contract check: API field names used by frontend/app.js exist on the models."""

import re
from pathlib import Path

from app.models import ErrorDetail, ErrorResponse, EnvironmentReport, HourlyAnalysis

APP_JS = Path(__file__).resolve().parent.parent / "frontend" / "app.js"

# JS variable (as accessed in app.js) -> models whose fields it may refer to.
# `body` is either a report (200) or an error envelope (non-200).
VARIABLE_MODELS = {
    "report": [EnvironmentReport],
    "current": [HourlyAnalysis],
    "hour": [HourlyAnalysis],
    "body": [EnvironmentReport, ErrorResponse],
}
ERROR_VARIABLE = "body.error"


def _fields(*models):
    names = set()
    for model in models:
        names |= set(model.model_fields)
    return names


def _strip_comments(source):
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$|(?<=\s)//.*$", "", source)


def _referenced(source, variable):
    pattern = r"(?<![\w.])" + re.escape(variable) + r"\.([A-Za-z_]\w*)"
    return set(re.findall(pattern, source))


def test_app_js_exists():
    assert APP_JS.is_file()


def test_every_referenced_field_exists_on_a_model():
    source = _strip_comments(APP_JS.read_text(encoding="utf-8"))
    problems = []
    for variable, models in VARIABLE_MODELS.items():
        allowed = _fields(*models)
        for name in sorted(_referenced(source, variable)):
            if name not in allowed:
                problems.append(f"{variable}.{name}")
    allowed_error = _fields(ErrorDetail)
    for name in sorted(_referenced(source, ERROR_VARIABLE)):
        if name not in allowed_error:
            problems.append(f"{ERROR_VARIABLE}.{name}")
    assert not problems, f"fields not on API models: {problems}"


def test_frontend_references_the_core_fields():
    """Guards against the extraction silently matching nothing."""
    source = _strip_comments(APP_JS.read_text(encoding="utf-8"))
    assert {"latitude", "longitude", "current", "hourly", "warnings"} <= (
        _referenced(source, "report") | _referenced(source, "body")
    )
    assert {"time", "aqi", "aqi_category", "temperature", "uv_index", "recommendations"} <= (
        _referenced(source, "current") | _referenced(source, "hour")
    )
    assert "message" in _referenced(source, ERROR_VARIABLE)
