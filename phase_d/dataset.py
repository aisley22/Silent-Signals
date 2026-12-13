"""Read the Phase D observation table onto a regular hourly UTC grid.

Offline only: no network, no clock, no environment variables. The file hash is
checked before any row is parsed. ``quality_summary`` reports data quality
only and never computes a forecast or an error against a forecast.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Union

import numpy as np

from phase_d.errors import DatasetError

MANIFEST_PATH = Path("data/manifest.json")

REQUIRED_COLUMNS = ("location_id", "time")
VALUE_FIELDS = (
    "us_aqi",
    "pm2_5",
    "pm10",
    "nitrogen_dioxide",
    "ozone",
    "sulphur_dioxide",
    "carbon_monoxide",
    "temperature_2m",
    "relative_humidity_2m",
    "wind_speed_10m",
    "precipitation",
)

MANIFEST_REQUIRED_KEYS = (
    "dataset_id",
    "source",
    "retrieval_date",
    "row_counts",
    "sha256",
)
_MAX_MANIFEST_LIST = 100
_MAX_MANIFEST_BYTES = 1_000_000
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class HourlySeries:
    """One location on a regular hourly UTC grid; NaN marks missing values."""

    location_id: str
    times: np.ndarray  # datetime64[h], strictly increasing, step exactly 1 hour
    values: dict  # field name -> float64 array aligned with ``times``


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_time(text: str, location: str, line: int) -> np.datetime64:
    raw = (text or "").strip()
    candidate = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise DatasetError(
            f"unparseable time {raw!r} for location {location!r} (line {line})"
        ) from None
    if parsed.tzinfo is not None:
        if parsed.utcoffset().total_seconds() != 0:
            raise DatasetError(
                f"time {raw!r} for location {location!r} is not UTC (line {line})"
            )
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    if parsed.minute or parsed.second or parsed.microsecond:
        raise DatasetError(
            f"non-hourly timestamp {raw!r} for location {location!r}"
        )
    return np.datetime64(parsed, "h")


def _parse_value(text: str, field: str, location: str, when: np.datetime64) -> float:
    raw = (text or "").strip()
    if raw == "" or raw.lower() == "nan":
        return math.nan
    try:
        number = float(raw)
    except ValueError:
        raise DatasetError(
            f"non-numeric {field} value {raw!r} for location {location!r} at {when}"
        ) from None
    if not math.isfinite(number):
        raise DatasetError(
            f"non-finite {field} value {raw!r} for location {location!r} at {when}"
        )
    return number


def load_observations(path: Path, expected_sha256: str) -> dict[str, HourlySeries]:
    """Load the table at ``path`` after verifying its sha256.

    Raises ``DatasetError`` for a missing file, a hash mismatch (raised before
    any parsing), duplicate or unsorted timestamps, and non-hourly timestamps.
    """
    path = Path(path)
    if not path.is_file():
        raise DatasetError(f"dataset file not found: {path}")
    actual = _sha256_of(path)
    if actual != str(expected_sha256).strip().lower():
        raise DatasetError(
            f"dataset hash mismatch for {path}: expected {expected_sha256}, got {actual}"
        )

    rows: dict[str, list] = {}
    with open(path, "r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        header = reader.fieldnames or []
        missing = [c for c in REQUIRED_COLUMNS if c not in header]
        if missing:
            raise DatasetError(f"dataset {path} lacks required column(s): {missing}")
        present = [f for f in VALUE_FIELDS if f in header]
        seen: dict[str, set] = {}
        last: dict[str, np.datetime64] = {}
        for row in reader:
            line = reader.line_num
            location = (row.get("location_id") or "").strip()
            if not location:
                raise DatasetError(f"empty location_id (line {line})")
            when = _parse_time(row.get("time", ""), location, line)
            if when in seen.setdefault(location, set()):
                raise DatasetError(
                    f"duplicate timestamp {when} for location {location!r}"
                )
            if location in last and when < last[location]:
                raise DatasetError(
                    f"unsorted timestamp {when} after {last[location]} "
                    f"for location {location!r}"
                )
            seen[location].add(when)
            last[location] = when
            values = [_parse_value(row.get(f), f, location, when) for f in present]
            rows.setdefault(location, []).append((when, values))

    out: dict[str, HourlySeries] = {}
    for location, items in rows.items():
        first, final = items[0][0], items[-1][0]
        grid = np.arange(first, final + np.timedelta64(1, "h"), np.timedelta64(1, "h"))
        grid = grid.astype("datetime64[h]")
        arrays = {f: np.full(grid.shape[0], np.nan, dtype=np.float64) for f in present}
        for when, values in items:
            idx = int((when - first) / np.timedelta64(1, "h"))
            for field, value in zip(present, values):
                arrays[field][idx] = value
        out[location] = HourlySeries(location_id=location, times=grid, values=arrays)
    return out


def quality_summary(series: Mapping[str, HourlySeries]) -> dict[str, dict]:
    """Data-quality facts per location. Reports nothing else.

    Per location: ``rows``, ``missing_rate`` (field -> share of NaN),
    ``duplicate_timestamps`` (count of repeated grid times) and
    ``gaps`` (count of runs of consecutive hours where every field is NaN).
    """
    summary: dict[str, dict] = {}
    for location, item in series.items():
        n = int(item.times.shape[0])
        rates = {
            f: (float(np.isnan(arr).sum()) / n if n else 0.0)
            for f, arr in item.values.items()
        }
        duplicates = n - int(np.unique(item.times).shape[0])
        if item.values and n:
            empty = np.all(np.stack([np.isnan(a) for a in item.values.values()]), axis=0)
        else:
            empty = np.zeros(n, dtype=bool)
        starts = empty & ~np.concatenate(([False], empty[:-1])) if n else empty
        summary[location] = {
            "rows": n,
            "missing_rate": rates,
            "duplicate_timestamps": duplicates,
            "gaps": int(starts.sum()),
        }
    return summary


def _reject_row_data(node: Any, where: str) -> None:
    if isinstance(node, dict):
        for key, child in node.items():
            _reject_row_data(child, f"{where}.{key}")
    elif isinstance(node, list):
        if len(node) > _MAX_MANIFEST_LIST or any(
            isinstance(c, (dict, list)) for c in node
        ):
            raise DatasetError(f"manifest contains data rows at {where}")
        for child in node:
            _reject_row_data(child, where)


def check_manifest(source: Union[str, Path, Mapping, None] = None) -> dict:
    """Validate the manifest (default ``data/manifest.json``) or a parsed dict.

    Requires dataset_id, source, retrieval_date, row_counts and sha256, and
    rejects any large or record-like list (no data rows in the manifest).
    Returns the parsed manifest.
    """
    if source is None:
        source = MANIFEST_PATH
    if isinstance(source, Mapping):
        manifest = dict(source)
    else:
        path = Path(source)
        if not path.is_file():
            raise DatasetError(f"manifest file not found: {path}")
        if path.stat().st_size > _MAX_MANIFEST_BYTES:
            raise DatasetError(f"manifest {path} is too large to be a manifest")
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            raise DatasetError(f"manifest {path} is not valid JSON: {exc}") from None
        if not isinstance(manifest, dict):
            raise DatasetError(f"manifest {path} must be a JSON object")
    absent = [k for k in MANIFEST_REQUIRED_KEYS if k not in manifest]
    if absent:
        raise DatasetError(f"manifest lacks required key(s): {absent}")
    if not _SHA256_RE.match(str(manifest["sha256"]).lower()):
        raise DatasetError("manifest sha256 is not a 64-digit hex value")
    counts = manifest["row_counts"]
    if isinstance(counts, dict):
        ok = bool(counts) and all(
            isinstance(v, int) and not isinstance(v, bool) and v >= 0
            for v in counts.values()
        )
    else:
        ok = isinstance(counts, int) and not isinstance(counts, bool) and counts >= 0
    if not ok:
        raise DatasetError("manifest row_counts must be counts (integers), not rows")
    _reject_row_data(manifest, "manifest")
    return manifest
