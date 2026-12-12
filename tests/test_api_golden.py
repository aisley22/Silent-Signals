"""Regression guards: a golden report and an API contract snapshot.

The two JSON files in tests/fixtures are compared with what the application
produces now. A difference means the report content or the API contract
changed. If the change is deliberate, regenerate the files (see
tests/fixtures/README.md) and review the git diff.

Files are written ONLY when the environment variable UPDATE_SNAPSHOTS is "1".
Only ``requests.get`` is replaced (tests/http_fakes.py); no network is used.
"""

import difflib
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from http_fakes import install_fake, make_now

from app import pipeline
from app.api import ERROR_CODES, app

FIXTURES_DIR = Path(__file__).parent / "fixtures"
GOLDEN_PATH = FIXTURES_DIR / "report_golden.json"
CONTRACT_PATH = FIXTURES_DIR / "contract_snapshot.json"

URL = "/report?latitude=52.52&longitude=13.41"
CURRENT_HOUR_PREFIX = "current hour unavailable"
MAX_DIFF_LINES = 60


# --- Helpers -----------------------------------------------------------------


def _pretty(data):
    return json.dumps(data, indent=2, sort_keys=False, ensure_ascii=False) + "\n"


def compare_or_update(path, actual):
    """Assert that ``actual`` equals the JSON stored in ``path``.

    The file is rewritten only when UPDATE_SNAPSHOTS=1. In that case the
    comparison still runs afterwards, against the freshly written file.
    """
    path = Path(path)
    if os.environ.get("UPDATE_SNAPSHOTS") == "1":
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(_pretty(actual))
        print(f"UPDATED {path.name}")
    elif not path.exists():
        pytest.fail(
            f"{path.name} does not exist. Generate it once with "
            "UPDATE_SNAPSHOTS=1 (see tests/fixtures/README.md)."
        )

    with open(path, encoding="utf-8") as f:
        expected = json.load(f)
    if actual != expected:
        diff = list(
            difflib.unified_diff(
                _pretty(expected).splitlines(),
                _pretty(actual).splitlines(),
                fromfile=f"{path.name} (stored)",
                tofile="current behavior",
                lineterm="",
            )
        )
        shown = diff[:MAX_DIFF_LINES]
        if len(diff) > MAX_DIFF_LINES:
            shown.append(f"... {len(diff) - MAX_DIFF_LINES} more diff lines")
        raise AssertionError(
            f"{path.name} differs from current behavior. If the change is "
            "deliberate, regenerate with UPDATE_SNAPSHOTS=1 and review the diff.\n"
            + "\n".join(shown)
        )


def strip_variable_fields(body):
    """Return a copy of a report without the clock-dependent parts.

    ``current`` depends on the real clock (which hour is "now"), and so does
    the "current hour unavailable" warning. Everything else is stable.
    """
    result = {key: value for key, value in body.items() if key != "current"}
    result["warnings"] = [
        w for w in body["warnings"] if not w.startswith(CURRENT_HOUR_PREFIX)
    ]
    return result


def _schema_type(schema):
    """Type name of a parameter schema: 'type', or first non-null of anyOf."""
    if "type" in schema:
        return schema["type"]
    for option in schema.get("anyOf", []):
        if option.get("type") != "null":
            return option.get("type")
    return None


def _model_name(response):
    schema = response.get("content", {}).get("application/json", {}).get("schema", {})
    ref = schema.get("$ref")
    return ref.rsplit("/", 1)[-1] if ref else None


# FastAPI adds these two schemas on its own for its default 422 response.
# They are not part of our contract, so they are left out.
FRAMEWORK_SCHEMAS = {"HTTPValidationError", "ValidationError"}


def contract_summary(openapi, error_codes):
    """Reduce an OpenAPI document to the parts that form our contract.

    Titles, descriptions, anyOf layouts, examples, the OpenAPI version and
    the info block are left out, so a FastAPI upgrade does not fail the test.
    """
    paths = {}
    for path, methods in openapi.get("paths", {}).items():
        for method, operation in methods.items():
            responses = operation.get("responses", {})
            parameters = [
                {
                    "name": p["name"],
                    "required": p.get("required", False),
                    "type": _schema_type(p.get("schema", {})),
                }
                for p in operation.get("parameters", [])
            ]
            models = {}
            for status, response in responses.items():
                name = _model_name(response)
                if name:
                    models[status] = name
            paths[f"{method.upper()} {path}"] = {
                "responses": sorted(responses),
                "parameters": sorted(parameters, key=lambda p: p["name"]),
                "models": dict(sorted(models.items())),
            }

    schemas = {}
    components = openapi.get("components", {}).get("schemas", {})
    for name, schema in sorted(components.items()):
        if name in FRAMEWORK_SCHEMAS:
            continue
        schemas[name] = {
            "properties": sorted(schema.get("properties", {})),
            "required": sorted(schema.get("required", [])),
        }

    return {
        "paths": dict(sorted(paths.items())),
        "schemas": schemas,
        "error_codes": sorted(error_codes),
    }


# --- Golden report -----------------------------------------------------------


def test_golden_report_fixed_time(monkeypatch):
    install_fake(monkeypatch)
    original = pipeline.get_environment_report

    def wrapper(latitude, longitude, now=None):
        return original(latitude, longitude, now=make_now())

    monkeypatch.setattr(pipeline, "get_environment_report", wrapper)

    response = TestClient(app).get(URL)

    assert response.status_code == 200
    compare_or_update(GOLDEN_PATH, response.json())


def test_golden_report_real_clock(monkeypatch):
    """Real clock: compare only the parts that do not depend on it. Never writes."""
    install_fake(monkeypatch)

    response = TestClient(app).get(URL)

    assert response.status_code == 200
    body = response.json()
    with open(GOLDEN_PATH, encoding="utf-8") as f:
        golden = json.load(f)

    stripped = strip_variable_fields(body)
    assert stripped == strip_variable_fields(golden)

    assert body["current"] is None or body["current"] in body["hourly"]
    removed = [w for w in body["warnings"] if w not in stripped["warnings"]]
    assert all(w.startswith(CURRENT_HOUR_PREFIX) for w in removed)


# --- Contract snapshot -------------------------------------------------------


def test_contract_snapshot():
    summary = contract_summary(app.openapi(), ERROR_CODES)
    compare_or_update(CONTRACT_PATH, summary)


# --- Tests of the helpers ----------------------------------------------------


def test_compare_or_update_never_writes_without_switch(tmp_path, monkeypatch):
    monkeypatch.delenv("UPDATE_SNAPSHOTS", raising=False)
    path = tmp_path / "snap.json"
    path.write_text(_pretty({"a": 1}), encoding="utf-8")
    before = path.read_bytes()

    with pytest.raises(AssertionError, match="differs"):
        compare_or_update(path, {"a": 2})

    assert path.read_bytes() == before


def test_compare_or_update_rewrites_with_switch(tmp_path, monkeypatch):
    path = tmp_path / "snap.json"
    path.write_text(_pretty({"a": 1}), encoding="utf-8")
    monkeypatch.setenv("UPDATE_SNAPSHOTS", "1")

    compare_or_update(path, {"a": 2})
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": 2}
    compare_or_update(path, {"a": 2})  # a second call with the same data passes

    monkeypatch.delenv("UPDATE_SNAPSHOTS")
    compare_or_update(path, {"a": 2})


def test_compare_or_update_missing_file_fails_without_creating(tmp_path, monkeypatch):
    monkeypatch.delenv("UPDATE_SNAPSHOTS", raising=False)
    path = tmp_path / "missing.json"

    with pytest.raises(pytest.fail.Exception, match="UPDATE_SNAPSHOTS=1"):
        compare_or_update(path, {"a": 1})

    assert not path.exists()


def test_strip_variable_fields():
    body = {
        "latitude": 1.0,
        "current": {"time": "t"},
        "hourly": [],
        "warnings": ["current hour unavailable: x", "air_quality: boom"],
    }
    result = strip_variable_fields(body)

    assert "current" not in result
    assert result["warnings"] == ["air_quality: boom"]
    assert "current" in body  # the input is not changed


def test_contract_summary_on_small_document():
    openapi = {
        "openapi": "3.1.0",
        "info": {"title": "x"},
        "paths": {
            "/r": {
                "get": {
                    "parameters": [
                        {"name": "b", "required": False,
                         "schema": {"anyOf": [{"type": "null"}, {"type": "integer"}]}},
                        {"name": "a", "required": True, "schema": {"type": "number"}},
                    ],
                    "responses": {
                        "422": {"content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/Err"}}}},
                        "200": {"content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/Ok"}}}},
                        "204": {"description": "none"},
                    },
                }
            }
        },
        "components": {"schemas": {
            "Ok": {"title": "Ok", "properties": {"z": {}, "y": {}}, "required": ["z"]},
            "Err": {"properties": {"e": {}}},
            "ValidationError": {"properties": {"loc": {}}},
        }},
    }

    assert contract_summary(openapi, ("b", "a")) == {
        "paths": {"GET /r": {
            "responses": ["200", "204", "422"],
            "parameters": [
                {"name": "a", "required": True, "type": "number"},
                {"name": "b", "required": False, "type": "integer"},
            ],
            "models": {"200": "Ok", "422": "Err"},
        }},
        "schemas": {
            "Err": {"properties": ["e"], "required": []},
            "Ok": {"properties": ["y", "z"], "required": ["z"]},
        },
        "error_codes": ["a", "b"],
    }
