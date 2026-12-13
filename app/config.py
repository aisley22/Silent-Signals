"""Settings for Silent Signals, read from environment variables.

Settings are read every time ``get_settings()`` is called. Nothing is
cached and no files are read, so tests can change the environment freely.
"""

import math
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.errors import ConfigurationError

DEFAULT_AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
DEFAULT_WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_TIMEOUT_SECONDS = 20
DEFAULT_FORECAST_DAYS = 1

MIN_FORECAST_DAYS = 1
MAX_FORECAST_DAYS = 7

AIR_QUALITY_URL_VAR = "SILENT_SIGNALS_AIR_QUALITY_URL"
WEATHER_URL_VAR = "SILENT_SIGNALS_WEATHER_URL"
TIMEOUT_VAR = "SILENT_SIGNALS_TIMEOUT_SECONDS"
FORECAST_DAYS_VAR = "SILENT_SIGNALS_FORECAST_DAYS"
CORS_ORIGINS_VAR = "SILENT_SIGNALS_CORS_ORIGINS"


@dataclass(frozen=True)
class Settings:
    """All configurable values. Defaults match the original hard-coded ones."""

    air_quality_url: str = DEFAULT_AIR_QUALITY_URL
    weather_url: str = DEFAULT_WEATHER_URL
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    forecast_days: int = DEFAULT_FORECAST_DAYS
    cors_origins: tuple[str, ...] = ()


def _read_text(name):
    """Return the variable's text, or None if unset, empty or only spaces."""
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return None
    return value.strip()


def _parse_url(name, default):
    text = _read_text(name)
    if text is None:
        return default
    if not (text.startswith("http://") or text.startswith("https://")):
        raise ConfigurationError(
            f"{name} must start with http:// or https://, got {text!r}"
        )
    return text


def _parse_timeout(name, default):
    text = _read_text(name)
    if text is None:
        return default
    message = f"{name} must be a number greater than 0, got {text!r}"
    try:
        number = float(text)
    except ValueError:
        raise ConfigurationError(message) from None
    if not math.isfinite(number) or number <= 0:
        raise ConfigurationError(message)
    return number


def _parse_forecast_days(name, default):
    text = _read_text(name)
    if text is None:
        return default
    message = (
        f"{name} must be a whole number from "
        f"{MIN_FORECAST_DAYS} to {MAX_FORECAST_DAYS}, got {text!r}"
    )
    try:
        number = int(text)
    except ValueError:
        raise ConfigurationError(message) from None
    if not MIN_FORECAST_DAYS <= number <= MAX_FORECAST_DAYS:
        raise ConfigurationError(message)
    return number


def _parse_cors_origins(name, default):
    """Parse a comma-separated list of browser origins (no wildcard)."""
    text = _read_text(name)
    if text is None:
        return default
    origins = []
    for raw in text.split(","):
        entry = raw.strip()
        if entry == "":
            continue
        if entry.endswith("/"):
            entry = entry[:-1]
        if entry == "*" or not (
            entry.startswith("http://") or entry.startswith("https://")
        ):
            raise ConfigurationError(
                f"{name} entries must be http:// or https:// origins "
                f"(no '*'), got {raw.strip()!r}"
            )
        try:
            parsed = urlsplit(entry)
            bad = bool(
                parsed.path or parsed.query or parsed.fragment or not parsed.netloc
            )
        except ValueError:
            bad = True
        if bad or "?" in entry or "#" in entry:
            raise ConfigurationError(
                f"{name} entries must be origins without a path, query or "
                f"fragment, got {raw.strip()!r}"
            )
        origins.append(entry)
    return tuple(dict.fromkeys(origins))


def get_settings():
    """Read the environment now and return a new Settings object."""
    return Settings(
        air_quality_url=_parse_url(AIR_QUALITY_URL_VAR, DEFAULT_AIR_QUALITY_URL),
        weather_url=_parse_url(WEATHER_URL_VAR, DEFAULT_WEATHER_URL),
        timeout_seconds=_parse_timeout(TIMEOUT_VAR, DEFAULT_TIMEOUT_SECONDS),
        forecast_days=_parse_forecast_days(FORECAST_DAYS_VAR, DEFAULT_FORECAST_DAYS),
        cors_origins=_parse_cors_origins(CORS_ORIGINS_VAR, ()),
    )
