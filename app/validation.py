"""Central validation of readings and coordinates.

Valid ranges (all inclusive):
- AQI: 0 to 500
- Temperature: -90 to 60 degrees Celsius (assumption)
- UV index: 0 to 20 (assumption)
- Latitude: -90 to 90
- Longitude: -180 to 180

The temperature and UV ranges are assumptions: they are wider than recorded
extremes and only exist to reject sensor garbage.

Rules for readings:
- Booleans are always rejected (True would otherwise convert to 1.0).
- Numeric strings such as "35" are accepted and converted to float.
- None, non-numeric strings, NaN, infinity and unexpected types give None.

The reading validators return a float or None. validate_coordinates raises
InvalidCoordinatesError instead, because a bad coordinate is a caller mistake.
"""

import math

from app.errors import InvalidCoordinatesError

AQI_RANGE = (0, 500)
TEMPERATURE_RANGE = (-90, 60)
UV_RANGE = (0, 20)
LATITUDE_RANGE = (-90, 90)
LONGITUDE_RANGE = (-180, 180)


def _to_valid_float(value, low, high):
    """Return value as a float if it is finite and within [low, high], else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    if number < low or number > high:
        return None
    return number


def validate_aqi(value):
    """Return the AQI as a float, or None if it is not a valid reading."""
    return _to_valid_float(value, *AQI_RANGE)


def validate_temperature(value):
    """Return the temperature in Celsius as a float, or None if invalid."""
    return _to_valid_float(value, *TEMPERATURE_RANGE)


def validate_uv(value):
    """Return the UV index as a float, or None if invalid."""
    return _to_valid_float(value, *UV_RANGE)


def _validate_coordinate(name, value, value_range):
    """Return one coordinate as a float or raise InvalidCoordinatesError."""
    low, high = value_range
    number = _to_valid_float(value, low, high)
    if number is None:
        raise InvalidCoordinatesError(
            f"{name} must be a number between {low} and {high}, got {value!r}"
        )
    return number


def validate_coordinates(latitude, longitude):
    """Return (latitude, longitude) as floats or raise InvalidCoordinatesError."""
    lat = _validate_coordinate("latitude", latitude, LATITUDE_RANGE)
    lon = _validate_coordinate("longitude", longitude, LONGITUDE_RANGE)
    return lat, lon
