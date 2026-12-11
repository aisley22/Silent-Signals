# Field names requested from the Open-Meteo APIs and used to build each
# normalized record. Keeping them in one place avoids duplicated lists.

AIR_QUALITY_FIELDS = [
    "us_aqi",
    "pm2_5",
    "pm10",
    "nitrogen_dioxide",
    "ozone",
    "sulphur_dioxide",
    "carbon_monoxide",
]

WEATHER_FIELDS = [
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation",
    "wind_speed_10m",
    "weather_code",
    "uv_index",
]
