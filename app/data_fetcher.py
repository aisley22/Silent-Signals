
import requests

AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"


def fetch_air_quality(latitude, longitude):
    """Fetch air-quality forecast data from Open-Meteo."""

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": [
            "us_aqi",
            "pm2_5",
            "pm10",
            "nitrogen_dioxide",
            "ozone",
            "sulphur_dioxide",
            "carbon_monoxide"
        ],
        "forecast_days": 1,
        "timezone": "auto"
    }

    response = requests.get(
        AIR_QUALITY_URL,
        params=params,
        timeout=20
    )

    response.raise_for_status()
    return response.json()


def fetch_weather(latitude, longitude):
    """Fetch weather forecast data from Open-Meteo."""

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "hourly": [
            "temperature_2m",
            "relative_humidity_2m",
            "precipitation",
            "wind_speed_10m",
            "weather_code",
            "uv_index"
        ],
        "forecast_days": 1,
        "timezone": "auto"
    }

    response = requests.get(
        WEATHER_URL,
        params=params,
        timeout=20
    )

    response.raise_for_status()
    return response.json()
