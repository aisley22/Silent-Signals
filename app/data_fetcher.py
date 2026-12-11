import requests

from app.config import (
    DEFAULT_AIR_QUALITY_URL,
    DEFAULT_WEATHER_URL,
    get_settings,
)
from app.constants import AIR_QUALITY_FIELDS, WEATHER_FIELDS
from app.errors import (
    DataFetchError,
    FetchHTTPError,
    FetchTimeoutError,
    MalformedResponseError,
)
from app.validation import validate_coordinates

AIR_QUALITY_URL = DEFAULT_AIR_QUALITY_URL
WEATHER_URL = DEFAULT_WEATHER_URL


def _read_reason(response):
    """Return the API's 'reason' text (max 200 chars), or None."""

    try:
        body = response.json()
    except ValueError:
        return None
    if isinstance(body, dict) and isinstance(body.get("reason"), str):
        return body["reason"][:200]
    return None


def _get_json(url, params, timeout):
    """GET a URL and return parsed JSON, raising typed errors on failure."""

    try:
        response = requests.get(url, params=params, timeout=timeout)
        response.raise_for_status()
    except requests.exceptions.Timeout as exc:
        raise FetchTimeoutError(f"Request to {url} timed out") from exc
    except requests.exceptions.HTTPError as exc:
        status = response.status_code
        reason = _read_reason(response)
        message = f"Request to {url} failed with HTTP status {status}"
        if reason:
            message += f": {reason}"
        raise FetchHTTPError(
            message,
            status_code=status,
            reason=reason,
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise DataFetchError(f"Request to {url} failed: {exc}") from exc

    try:
        data = response.json()
    except ValueError as exc:
        raise MalformedResponseError(
            f"Response from {url} is not valid JSON"
        ) from exc

    if not isinstance(data, dict) or not isinstance(data.get("hourly"), dict):
        raise MalformedResponseError(
            f"Response from {url} has no 'hourly' object"
        )

    return data


def fetch_air_quality(latitude, longitude):
    """Fetch air-quality forecast data from Open-Meteo."""

    latitude, longitude = validate_coordinates(latitude, longitude)
    settings = get_settings()

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": list(AIR_QUALITY_FIELDS),
        "forecast_days": settings.forecast_days,
        "timezone": "auto"
    }

    return _get_json(
        settings.air_quality_url, params, settings.timeout_seconds
    )


def fetch_weather(latitude, longitude):
    """Fetch weather forecast data from Open-Meteo."""

    latitude, longitude = validate_coordinates(latitude, longitude)
    settings = get_settings()

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": list(WEATHER_FIELDS),
        "forecast_days": settings.forecast_days,
        "timezone": "auto"
    }

    return _get_json(settings.weather_url, params, settings.timeout_seconds)
