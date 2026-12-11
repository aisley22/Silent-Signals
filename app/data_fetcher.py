import requests

from app.constants import AIR_QUALITY_FIELDS, WEATHER_FIELDS
from app.errors import (
    DataFetchError,
    FetchHTTPError,
    FetchTimeoutError,
    MalformedResponseError,
)
from app.validation import validate_coordinates

AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"


def _get_json(url, params):
    """GET a URL and return parsed JSON, raising typed errors on failure."""

    try:
        response = requests.get(url, params=params, timeout=20)
        response.raise_for_status()
    except requests.exceptions.Timeout as exc:
        raise FetchTimeoutError(f"Request to {url} timed out") from exc
    except requests.exceptions.HTTPError as exc:
        status = response.status_code
        raise FetchHTTPError(
            f"Request to {url} failed with HTTP status {status}",
            status_code=status,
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

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": list(AIR_QUALITY_FIELDS),
        "forecast_days": 1,
        "timezone": "auto"
    }

    return _get_json(AIR_QUALITY_URL, params)


def fetch_weather(latitude, longitude):
    """Fetch weather forecast data from Open-Meteo."""

    latitude, longitude = validate_coordinates(latitude, longitude)

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": list(WEATHER_FIELDS),
        "forecast_days": 1,
        "timezone": "auto"
    }

    return _get_json(WEATHER_URL, params)
