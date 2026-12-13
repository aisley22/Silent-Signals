"""Parsing of SILENT_SIGNALS_CORS_ORIGINS in app/config.py.

Property 1 (origin list normalization) and Property 3 (malformed entries are
rejected) of the deployment-and-finalization design.

**Validates: Requirements 3.3**
**Validates: Requirements 3.4, 3.5**

The repository does not use hypothesis, so the properties are checked over
deterministic pseudo-random cases (seeded). No network is used.
"""

import random
import string

import pytest

from app.config import CORS_ORIGINS_VAR, _parse_cors_origins, get_settings
from app.errors import ConfigurationError

CASE_COUNT = 150
DEFAULT = ("sentinel-default",)
_LABEL_CHARS = string.ascii_lowercase + string.digits


def _origin(rng):
    scheme = rng.choice(["http", "https"])
    labels = [
        "".join(rng.choice(_LABEL_CHARS) for _ in range(rng.randint(1, 8)))
        for _ in range(rng.randint(1, 3))
    ]
    host = ".".join(labels)
    if rng.random() < 0.4:
        host += f":{rng.randint(1, 65535)}"
    return f"{scheme}://{host}"


def _spaces(rng):
    return " " * rng.randint(0, 3)


def _make_valid_cases():
    rng = random.Random(20240602)
    cases = []
    for _ in range(CASE_COUNT):
        pool = [_origin(rng) for _ in range(rng.randint(1, 4))]
        # Build the raw list with duplicates, blanks, spaces and trailing slashes.
        entries = [rng.choice(pool) for _ in range(rng.randint(1, 8))]
        entries.extend(pool)
        rng.shuffle(entries)
        raw_parts = []
        for entry in entries:
            raw = entry + ("/" if rng.random() < 0.3 else "")
            raw_parts.append(_spaces(rng) + raw + _spaces(rng))
            if rng.random() < 0.2:
                raw_parts.append(_spaces(rng))
        expected = tuple(dict.fromkeys(entries))
        cases.append((",".join(raw_parts), expected))
    return cases


def _make_invalid_cases():
    rng = random.Random(20240603)
    cases = []
    for index in range(CASE_COUNT):
        good = _origin(rng)
        kind = index % 7
        if kind == 0:
            bad = "*"
        elif kind == 1:
            bad = f"ftp://{good.split('://', 1)[1]}"
        elif kind == 2:
            bad = good.split("://", 1)[1]  # no scheme
        elif kind == 3:
            bad = good + "/" + rng.choice(["a", "api/v1", "x.html"])  # path
        elif kind == 4:
            bad = good + "?q=" + rng.choice(["1", "abc"])  # query
        elif kind == 5:
            bad = good + "#" + rng.choice(["frag", "top"])  # fragment
        else:
            bad = rng.choice(["http://", "https://", "https:///", "ws://h"])
        entries = [good, bad, _origin(rng)]
        rng.shuffle(entries)
        cases.append((bad, ",".join(entries)))
    return cases


VALID_CASES = _make_valid_cases()
INVALID_CASES = _make_invalid_cases()


@pytest.mark.parametrize("raw,expected", VALID_CASES)
def test_origin_list_is_trimmed_deduplicated_and_ordered(monkeypatch, raw, expected):
    monkeypatch.setenv(CORS_ORIGINS_VAR, raw)
    result = _parse_cors_origins(CORS_ORIGINS_VAR, DEFAULT)
    assert result == expected
    assert isinstance(result, tuple)
    assert len(set(result)) == len(result)
    assert all(not item.endswith("/") and item == item.strip() for item in result)


@pytest.mark.parametrize("bad,raw", INVALID_CASES)
def test_malformed_entry_is_rejected(monkeypatch, bad, raw):
    monkeypatch.setenv(CORS_ORIGINS_VAR, raw)
    with pytest.raises(ConfigurationError) as info:
        _parse_cors_origins(CORS_ORIGINS_VAR, DEFAULT)
    assert CORS_ORIGINS_VAR in str(info.value)


@pytest.mark.parametrize("value", [None, "", "   ", "\t"])
def test_unset_or_blank_returns_default(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(CORS_ORIGINS_VAR, raising=False)
    else:
        monkeypatch.setenv(CORS_ORIGINS_VAR, value)
    assert _parse_cors_origins(CORS_ORIGINS_VAR, DEFAULT) == DEFAULT
    assert get_settings().cors_origins == ()


def test_only_commas_and_spaces_yields_empty_tuple(monkeypatch):
    monkeypatch.setenv(CORS_ORIGINS_VAR, " , ,, ")
    assert _parse_cors_origins(CORS_ORIGINS_VAR, DEFAULT) == ()


def test_get_settings_exposes_parsed_origins(monkeypatch):
    monkeypatch.setenv(CORS_ORIGINS_VAR, "https://a.example/, https://a.example")
    assert get_settings().cors_origins == ("https://a.example",)


def test_get_settings_rejects_wildcard(monkeypatch):
    monkeypatch.setenv(CORS_ORIGINS_VAR, "*")
    with pytest.raises(ConfigurationError):
        get_settings()
