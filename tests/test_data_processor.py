
from app.data_processor import normalize_environment_data


def test_normalization():

    air_quality_data = {
        "hourly": {
            "time": ["2026-12-11T00:00", "2026-12-11T01:00"],
            "us_aqi": [50, 120],
            "pm2_5": [10, 30]
        }
    }

    weather_data = {
        "hourly": {
            "time": ["2026-12-11T00:00", "2026-12-11T01:00"],
            "temperature_2m": [25, 30],
            "uv_index": [3, 5]
        }
    }

    result = normalize_environment_data(
        air_quality_data,
        weather_data
    )

    assert len(result) == 2

    assert result[0]["time"] == "2026-12-11T00:00"
    assert result[0]["us_aqi"] == 50
    assert result[0]["temperature_2m"] == 25

    assert result[1]["us_aqi"] == 120
    assert result[1]["temperature_2m"] == 30


def test_missing_values():

    air_quality_data = {
        "hourly": {
            "time": ["2026-12-11T00:00"],
            "us_aqi": [None],
            "pm2_5": [None]
        }
    }

    weather_data = {
        "hourly": {
            "time": ["2026-12-11T00:00"],
            "temperature_2m": [None],
            "uv_index": [None]
        }
    }

    result = normalize_environment_data(
        air_quality_data,
        weather_data
    )

    assert len(result) == 1
    assert result[0]["us_aqi"] is None
    assert result[0]["temperature_2m"] is None
    assert result[0]["uv_index"] is None

