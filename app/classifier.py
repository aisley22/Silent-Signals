
import math


def classify_aqi(aqi):
    """
    Classify an AQI value using US AQI categories.
    """

    if aqi is None:
        return "Unknown"

    try:
        aqi = float(aqi)
    except (ValueError, TypeError):
        return "Unknown"

    # Handle NaN and infinite values
    if not math.isfinite(aqi):
        return "Unknown"

    if aqi < 0 or aqi > 500:
        return "Unknown"

    if aqi <= 50:
        return "Good"

    elif aqi <= 100:
        return "Moderate"

    elif aqi <= 150:
        return "Unhealthy for Sensitive Groups"

    elif aqi <= 200:
        return "Unhealthy"

    elif aqi <= 300:
        return "Very Unhealthy"

    else:
        return "Hazardous"
