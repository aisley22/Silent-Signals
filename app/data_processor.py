
def normalize_environment_data(air_quality_data, weather_data):
    """
    Combine air-quality and weather data into
    one hourly environmental dataset.
    Missing values are represented as None.
    """

    air_hourly = air_quality_data.get("hourly", {})
    weather_hourly = weather_data.get("hourly", {})

    records = {}

    def add_hourly_values(hourly_data, fields):
        times = hourly_data.get("time", [])

        for index, timestamp in enumerate(times):

            if timestamp not in records:
                records[timestamp] = {"time": timestamp}

            for field in fields:
                values = hourly_data.get(field, [])

                if index < len(values):
                    records[timestamp][field] = values[index]
                else:
                    records[timestamp][field] = None

    air_fields = [
        "us_aqi",
        "pm2_5",
        "pm10",
        "nitrogen_dioxide",
        "ozone",
        "sulphur_dioxide",
        "carbon_monoxide"
    ]

    weather_fields = [
        "temperature_2m",
        "relative_humidity_2m",
        "precipitation",
        "wind_speed_10m",
        "weather_code",
        "uv_index"
    ]

    add_hourly_values(air_hourly, air_fields)
    add_hourly_values(weather_hourly, weather_fields)

    return [
        records[timestamp]
        for timestamp in sorted(records)
    ]
