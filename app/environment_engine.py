
from app.classifier import classify_aqi
from app.recommendations import get_recommendations


def analyze_environment(record):
    """
    Analyse one normalized environmental record.
    """

    aqi = record.get("us_aqi")
    temperature = record.get("temperature_2m")
    uv_index = record.get("uv_index")

    # Classify the AQI
    aqi_category = classify_aqi(aqi)

    # Generate environmental recommendations
    recommendations = get_recommendations(
        aqi,
        temperature,
        uv_index
    )

    # Prepare the final analysis
    result = {
        "time": record.get("time"),
        "aqi": aqi,
        "aqi_category": aqi_category,
        "temperature": temperature,
        "uv_index": uv_index,
        "recommendations": recommendations
    }

    return result
