
def get_recommendations(aqi, temperature, uv_index):
    """
    Generate simple environmental recommendations
    based on AQI, temperature and UV index.
    """

    recommendations = []

    # Air quality recommendations
    if aqi is None:
        recommendations.append(
            "Air quality information is currently unavailable."
        )
    elif aqi > 100:
        recommendations.append(
            "Consider reducing prolonged outdoor activity."
        )
    elif aqi <= 50:
        recommendations.append(
            "Air quality is good for outdoor activities."
        )

    # Temperature recommendations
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
    if uv_index is None:
        recommendations.append(
            "UV information is currently unavailable."
        )
    elif uv_index >= 6:
        recommendations.append(
            "Use sun protection when spending time outdoors."
        )

    if not recommendations:
        recommendations.append(
            "No specific environmental precautions are indicated by the available readings."
        )

    return recommendations
