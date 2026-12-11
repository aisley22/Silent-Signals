from app.constants import AIR_QUALITY_FIELDS, WEATHER_FIELDS

ALL_FIELDS = AIR_QUALITY_FIELDS + WEATHER_FIELDS


def _get_hourly(data):
    """Return data["hourly"] if it is a dict, otherwise an empty dict."""
    if isinstance(data, dict) and isinstance(data.get("hourly"), dict):
        return data["hourly"]
    return {}


def normalize_environment_data(air_quality_data, weather_data):
    """
    Combine air-quality and weather data into
    one hourly environmental dataset.

    Every record has "time" plus every field in AIR_QUALITY_FIELDS and
    WEATHER_FIELDS. Missing values are represented as None.
    """

    air_hourly = _get_hourly(air_quality_data)
    weather_hourly = _get_hourly(weather_data)

    records = {}

    def add_hourly_values(hourly_data, fields):
        times = hourly_data.get("time")
        if not isinstance(times, list):
            return

        for index, timestamp in enumerate(times):
            if timestamp is None:
                continue

            if timestamp not in records:
                record = {"time": timestamp}
                for field in ALL_FIELDS:
                    record[field] = None
                records[timestamp] = record

            for field in fields:
                values = hourly_data.get(field)

                if isinstance(values, list) and index < len(values):
                    records[timestamp][field] = values[index]

    add_hourly_values(air_hourly, AIR_QUALITY_FIELDS)
    add_hourly_values(weather_hourly, WEATHER_FIELDS)

    return [
        records[timestamp]
        for timestamp in sorted(records)
    ]
