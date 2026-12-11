from app.validation import validate_aqi


def classify_aqi(aqi):
    """
    Classify an AQI value using US AQI categories.
    Invalid or unavailable readings return "Unknown".
    """

    aqi = validate_aqi(aqi)

    if aqi is None:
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
