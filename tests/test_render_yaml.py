"""Structural checks for the Render Blueprint (render.yaml).

Uses PyYAML when it is importable. PyYAML is not a project dependency, so a
small parser for the block-style subset used by render.yaml (nested mappings,
lists of mappings, plain or quoted scalars, full-line comments) is the
fallback. The fallback is strict: it raises on any line it cannot interpret,
so a malformed file fails the test instead of silently parsing to nothing.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

RENDER_YAML = Path(__file__).resolve().parent.parent / "render.yaml"


def _scalar(text: str):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    text = re.sub(r"\s+#.*$", "", text).strip()
    if text in ("true", "True"):
        return True
    if text in ("false", "False"):
        return False
    return text


def _prepare(raw: str):
    lines = []
    for number, line in enumerate(raw.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if "\t" in line[: len(line) - len(line.lstrip())]:
            raise ValueError(f"line {number}: tab indentation")
        lines.append([len(line) - len(line.lstrip()), line.strip(), number])
    return lines


def _parse_block(lines, i, indent):
    if lines[i][1].startswith("- ") or lines[i][1] == "-":
        return _parse_list(lines, i, indent)
    return _parse_mapping(lines, i, indent)


def _parse_list(lines, i, indent):
    items = []
    while i < len(lines) and lines[i][0] == indent and lines[i][1].startswith("-"):
        rest = lines[i][1][1:].strip()
        if not rest:
            raise ValueError(f"line {lines[i][2]}: empty list item")
        if re.match(r"^[A-Za-z_][\w-]*\s*:(\s|$)", rest):
            # Mapping item: re-seat the remainder as a line indented past "- ".
            lines[i] = [indent + 2, rest, lines[i][2]]
            item, i = _parse_mapping(lines, i, indent + 2)
            items.append(item)
        else:
            items.append(_scalar(rest))
            i += 1
    return items, i


def _parse_mapping(lines, i, indent):
    mapping = {}
    while i < len(lines) and lines[i][0] == indent and not lines[i][1].startswith("- "):
        text, number = lines[i][1], lines[i][2]
        match = re.match(r"^([A-Za-z_][\w-]*)\s*:(?:\s+(.*))?$", text)
        if not match:
            raise ValueError(f"line {number}: cannot parse {text!r}")
        key, value = match.group(1), match.group(2)
        i += 1
        if value is not None and value.strip():
            mapping[key] = _scalar(value)
        elif i < len(lines) and (
            lines[i][0] > indent
            or (lines[i][0] == indent and lines[i][1].startswith("- "))
        ):
            mapping[key], i = _parse_block(lines, i, lines[i][0])
        else:
            mapping[key] = None
    if i < len(lines) and lines[i][0] > indent:
        raise ValueError(f"line {lines[i][2]}: unexpected indentation")
    return mapping, i


def fallback_parse(raw: str):
    lines = _prepare(raw)
    assert lines, "render.yaml is empty"
    data, end = _parse_block(lines, 0, lines[0][0])
    if end != len(lines):
        raise ValueError(f"line {lines[end][2]}: unparsed content")
    return data


def load_render_yaml():
    raw = RENDER_YAML.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore
    except ImportError:
        return fallback_parse(raw)
    return yaml.safe_load(raw)


@pytest.fixture(scope="module")
def config():
    return load_render_yaml()


@pytest.fixture(scope="module")
def services(config):
    assert isinstance(config, dict)
    items = config.get("services")
    assert isinstance(items, list) and len(items) == 2
    return {svc["name"]: svc for svc in items}


@pytest.fixture(scope="module")
def api(services):
    return services["silent-signals-api"]


@pytest.fixture(scope="module")
def frontend(services):
    return services["silent-signals-frontend"]


def test_file_has_no_bom():
    assert not RENDER_YAML.read_bytes().startswith(b"\xef\xbb\xbf")


def test_fallback_parser_is_meaningful():
    parsed = fallback_parse(
        "# c\nservices:\n  - type: web\n    name: a\n    envVars:\n"
        "      - key: K\n        value: 1\n      - key: S\n        sync: false\n"
        "  - type: web\n    name: b\n    buildCommand: \"true\"\n"
    )
    assert parsed["services"][0]["envVars"] == [
        {"key": "K", "value": "1"},
        {"key": "S", "sync": False},
    ]
    assert parsed["services"][1]["buildCommand"] == "true"
    with pytest.raises(ValueError):
        fallback_parse("services:\n  - name: a\n   bad: indent\n")


def test_fallback_agrees_with_pyyaml_when_available():
    yaml = pytest.importorskip("yaml")
    raw = RENDER_YAML.read_text(encoding="utf-8")
    assert fallback_parse(raw) == yaml.safe_load(raw)


def test_service_names_and_types(api, frontend):
    assert api["type"] == "web"
    assert frontend["type"] == "web"
    assert api["runtime"] == "python"
    assert frontend["runtime"] == "static"


def test_api_commands_and_health_check(api):
    assert api["buildCommand"] == "pip install -r requirements.txt"
    start = api["startCommand"]
    assert start.startswith("uvicorn app.api:app")
    assert "--host 0.0.0.0" in start
    assert "--port $PORT" in start
    assert api["healthCheckPath"] == "/health"
    assert api["plan"] == "free"


def test_api_env_vars(api):
    env = {item["key"]: item for item in api["envVars"]}
    assert re.fullmatch(r"3\.\d+\.\d+", str(env["PYTHON_VERSION"]["value"]))
    cors = env["SILENT_SIGNALS_CORS_ORIGINS"]
    assert cors["sync"] is False
    assert "value" not in cors


def test_frontend_static_publish_path(frontend):
    assert frontend["staticPublishPath"] == "./frontend"
    assert "startCommand" not in frontend
    assert "healthCheckPath" not in frontend


def test_no_secret_shaped_values():
    raw = RENDER_YAML.read_text(encoding="utf-8")
    assert "-----BEGIN" not in raw
    assert not re.search(r"AKIA[0-9A-Z]{16}", raw)
    assert not re.search(r"\b(ghp|gho|ghs|sk|rk)_[A-Za-z0-9]{16,}", raw)
    assert not re.search(r"://[^/\s:@]+:[^/\s@]+@", raw)  # credentials in URL
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        assert not re.search(
            r"(?i)\b(token|secret|password|passwd|api_?key)\b\s*:\s*[^\s#]", stripped
        ), stripped


def test_env_var_values_are_not_secret_shaped(api):
    for item in api["envVars"]:
        if "value" in item:
            value = str(item["value"])
            assert len(value) < 32 and " " not in value
        else:
            assert item.get("sync") is False
