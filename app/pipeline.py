"""Run the whole flow for one location: fetch, normalize, analyze."""

from datetime import datetime, timedelta, timezone

from app import data_fetcher
from app.data_processor import normalize_environment_data
from app.environment_engine import analyze_environment
from app.errors import AllSourcesUnavailableError, DataFetchError
from app.validation import validate_coordinates


def get_environment_report(latitude, longitude, now=None):
    """Return a report with current, hourly and warnings for a location."""
    # Validate first: bad coordinates raise before any fetch happens.
    lat, lon = validate_coordinates(latitude, longitude)
    warnings = []

    # Call through the module so tests can replace the fetch functions.
    air, air_error = _fetch_source(
        "air_quality", data_fetcher.fetch_air_quality, lat, lon, warnings
    )
    weather, weather_error = _fetch_source(
        "weather", data_fetcher.fetch_weather, lat, lon, warnings
    )

    if air_error is not None and weather_error is not None:
        raise AllSourcesUnavailableError(
            "Both air quality and weather data are unavailable",
            errors=[air_error, weather_error],
        ) from air_error

    # A failed source is None, which the processor treats as "no data".
    records = normalize_environment_data(air, weather)
    hourly = [analyze_environment(record) for record in records]
    current = _select_current(hourly, weather, air, now, warnings)

    return {
        "latitude": lat,
        "longitude": lon,
        "current": current,
        "hourly": hourly,
        "warnings": warnings,
    }


def _fetch_source(name, fetch_function, lat, lon, warnings):
    """Call one fetch function. Return (data, None) or (None, error)."""
    try:
        return fetch_function(lat, lon), None
    except DataFetchError as error:
        warnings.append(f"{name} unavailable: {type(error).__name__}")
        return None, error


def _utc_offset_seconds(weather, air):
    """Return the first integer utc_offset_seconds (weather, then air), or None."""
    for data in (weather, air):
        if isinstance(data, dict):
            offset = data.get("utc_offset_seconds")
            if isinstance(offset, int) and not isinstance(offset, bool):
                return offset
    return None


def _current_hour_key(now, offset_seconds):
    """Return the location's local hour as 'YYYY-MM-DDTHH:00'."""
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)  # naive means UTC
    now_utc = now.astimezone(timezone.utc)
    local = now_utc + timedelta(seconds=offset_seconds)
    return local.strftime("%Y-%m-%dT%H:00")


def _select_current(hourly, weather, air, now, warnings):
    """Return the analysis for the current local hour, or None with a warning."""
    offset = _utc_offset_seconds(weather, air)
    if offset is None:
        warnings.append("current hour unavailable: no utc_offset_seconds")
        return None

    key = _current_hour_key(now, offset)
    for analysis in hourly:
        if analysis.get("time") == key:
            return analysis

    warnings.append(f"current hour unavailable: no data for {key}")
    return None
