"""Seeded synthetic builders for Phase D tests.

Test-support only. The data exercises code paths and is never evidence of
model quality. Builders return plain dictionaries of NumPy arrays or CSV
text in the dataset table format.
"""

import numpy as np

CSV_COLUMNS = [
    "location_id",
    "time",
    "us_aqi",
    "pm2_5",
    "pm10",
    "nitrogen_dioxide",
    "ozone",
    "sulphur_dioxide",
    "carbon_monoxide",
    "temperature_2m",
    "relative_humidity_2m",
    "wind_speed_10m",
    "precipitation",
]

FIELDS = CSV_COLUMNS[2:]

DEFAULT_START = "2024-01-01T00:00:00"


def hourly_grid(n_hours: int, start: str = DEFAULT_START) -> np.ndarray:
    """Regular hourly UTC grid as datetime64[h]."""
    return np.datetime64(start, "h") + np.arange(n_hours).astype("timedelta64[h]")


def ar1_series(
    n: int, seed: int, phi: float = 0.9, mean: float = 60.0, sigma: float = 5.0
) -> np.ndarray:
    """AR(1)-style AQI series clipped to [0, 500]."""
    rng = np.random.default_rng(seed)
    noise = rng.normal(0.0, sigma, size=n)
    values = np.empty(n)
    values[0] = mean + noise[0]
    for i in range(1, n):
        values[i] = mean + phi * (values[i - 1] - mean) + noise[i]
    return np.clip(values, 0.0, 500.0)


def tiny_series() -> dict:
    """Hand-checkable series: us_aqi is 10, 20, ..., 80 over 8 hours."""
    n = 8
    return {
        "location_id": np.array(["loc_a"] * n),
        "time": hourly_grid(n),
        "us_aqi": np.arange(1, n + 1, dtype=float) * 10.0,
    }


def build_observations(
    n_locations: int = 3,
    n_hours: int = 72,
    seed: int = 0,
    missing_rate: float = 0.0,
    start: str = DEFAULT_START,
) -> dict:
    """Return {'location_id', 'time', <field>...} arrays, one row per location-hour.

    Rows are sorted by location, then time. Each field gets NaN at roughly
    `missing_rate` of positions (chosen with the seeded generator).
    """
    if not 0.0 <= missing_rate <= 1.0:
        raise ValueError("missing_rate must be in [0, 1]")
    rng = np.random.default_rng(seed)
    grid = hourly_grid(n_hours, start)
    ids, times = [], []
    columns = {name: [] for name in FIELDS}
    for k in range(n_locations):
        aqi = ar1_series(n_hours, seed=int(rng.integers(0, 2**31 - 1)))
        ids.append(np.full(n_hours, f"loc_{k}"))
        times.append(grid)
        columns["us_aqi"].append(aqi)
        columns["pm2_5"].append(np.clip(aqi / 3.0 + rng.normal(0, 1, n_hours), 0, None))
        columns["pm10"].append(np.clip(aqi / 2.0 + rng.normal(0, 1, n_hours), 0, None))
        columns["nitrogen_dioxide"].append(rng.uniform(5, 40, n_hours))
        columns["ozone"].append(rng.uniform(20, 90, n_hours))
        columns["sulphur_dioxide"].append(rng.uniform(1, 15, n_hours))
        columns["carbon_monoxide"].append(rng.uniform(100, 600, n_hours))
        columns["temperature_2m"].append(
            15.0 + 8.0 * np.sin(2 * np.pi * np.arange(n_hours) / 24.0)
        )
        columns["relative_humidity_2m"].append(rng.uniform(30, 95, n_hours))
        columns["wind_speed_10m"].append(rng.uniform(0, 12, n_hours))
        columns["precipitation"].append(rng.choice([0.0, 0.0, 0.0, 0.5], n_hours))
    data = {
        "location_id": np.concatenate(ids),
        "time": np.concatenate(times),
    }
    for name in FIELDS:
        values = np.concatenate(columns[name]).astype(float)
        if missing_rate > 0.0:
            values[rng.random(values.shape[0]) < missing_rate] = np.nan
        data[name] = values
    return data


def to_csv_text(data: dict) -> str:
    """Render a builder result as CSV text in the dataset table format."""
    lines = [",".join(CSV_COLUMNS)]
    n = len(data["time"])
    for i in range(n):
        row = [str(data["location_id"][i]), f"{data['time'][i]}:00:00Z"]
        for name in FIELDS:
            if name in data:
                v = data[name][i]
                row.append("" if np.isnan(v) else repr(float(v)))
            else:
                row.append("")
        lines.append(",".join(row))
    return "\n".join(lines) + "\n"


def build_csv(**kwargs) -> str:
    """Convenience: build_observations(**kwargs) rendered as CSV text."""
    return to_csv_text(build_observations(**kwargs))
