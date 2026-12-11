from app.classifier import classify_aqi
from app.validation import validate_temperature, validate_uv

AQI_RECOMMENDATIONS = {
    "Good": "Air quality is good for outdoor activities.",
    "Moderate": "Air quality is acceptable, but unusually sensitive people should consider limiting prolonged outdoor exertion.",
    "Unhealthy for Sensitive Groups": "Consider reducing prolonged outdoor activity.",
    "Unhealthy": "Reduce prolonged outdoor exertion. People with heart or lung conditions should avoid it.",
    "Very Unhealthy": "Avoid outdoor exertion. Sensitive groups should stay indoors.",
    "Hazardous": "Stay indoors and avoid all outdoor activity. Follow local health authority guidance.",
    "Unknown": "Air quality information is currently unavailable.",
}


def get_recommendations(aqi, temperature, uv_index):
    """
    Generate simple environmental recommendations
    based on AQI, temperature and UV index.

    The air quality message always comes first. Invalid readings are
    treated as unavailable; this function does not raise for odd input.
    """

    recommendations = [
        AQI_RECOMMENDATIONS.get(
            classify_aqi(aqi), AQI_RECOMMENDATIONS["Unknown"]
        )
    ]

    # Temperature recommendations
    temperature = validate_temperature(temperature)
    if temperature is None:
        recommendations.append(
            "Temperature information is currently unavailable."
        )
    elif temperature >= 35:
        recommendations.append(
            "Stay hydrated and avoid strenuous outdoor activity during hotter periods."
        )
    elif temperature <= 15:
        recommendations.append(
            "Consider carrying an extra layer of clothing."
        )

    # UV recommendations
    uv_index = validate_uv(uv_index)
    if uv_index is None:
        recommendations.append(
            "UV information is currently unavailable."
        )
    elif uv_index >= 6:
        recommendations.append(
            "Use sun protection when spending time outdoors."
        )

    # Defensive guard: cannot trigger because the AQI message is always added.
    if not recommendations:
        recommendations.append(
            "No specific environmental precautions are indicated by the available readings."
        )

    return recommendations
