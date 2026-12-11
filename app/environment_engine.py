from app.classifier import classify_aqi
from app.recommendations import get_recommendations
from app.validation import validate_aqi, validate_temperature, validate_uv


def analyze_environment(record):
    """
    Analyse one normalized environmental record.

    Invalid or missing readings become None. A record that is not a
    dictionary is treated as an empty record.
    """

    if not isinstance(record, dict):
        record = {}

    # Validate each reading once; invalid values become None
    aqi = validate_aqi(record.get("us_aqi"))
    temperature = validate_temperature(record.get("temperature_2m"))
    uv_index = validate_uv(record.get("uv_index"))

    # Classify the AQI and build recommendations from validated values
    aqi_category = classify_aqi(aqi)
    recommendations = get_recommendations(aqi, temperature, uv_index)

    return {
        "time": record.get("time"),
        "aqi": aqi,
        "aqi_category": aqi_category,
        "temperature": temperature,
        "uv_index": uv_index,
        "recommendations": recommendations,
    }
