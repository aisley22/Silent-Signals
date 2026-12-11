# Silent Signals

## What it does

Silent Signals takes a latitude and longitude, fetches weather and air-quality data from [Open-Meteo](https://open-meteo.com/), and turns it into a report:

- the air quality index (AQI) and its category (for example "Good" or "Unhealthy"),
- the analysis for the current hour at that location,
- an hourly analysis (AQI, temperature, UV index),
- plain-language recommendations for each hour.

The report is available through a small HTTP API built with FastAPI.

## Setup

You need Python 3.11 or newer. From the repository root (a virtual environment is recommended):

```
pip install -r requirements.txt
```

This installs what is needed to run the server. To run the tests or the dataset scripts, install the development requirements instead (they include `requirements.txt`):

```
pip install -r requirements-dev.txt
```

Note: the dependency versions in both files are lower bounds only. They have not yet been verified in a clean installation.

## Run the tests

From the repository root:

```
python -m pytest
```

or just `pytest`. The tests run offline and need no network access. The live test (see [Live test](#live-test)) is skipped by default.

## Run the server

From the repository root:

```
uvicorn app.api:app --reload
```

The server listens on `http://127.0.0.1:8000` by default. Interactive documentation is at `http://127.0.0.1:8000/docs`, and the OpenAPI schema is at `http://127.0.0.1:8000/openapi.json`.

## Endpoints

### `GET /health`

Returns `{"status": "ok"}`. It does not call Open-Meteo.

### `GET /report`

Query parameters:

- `latitude`: from -90 to 90
- `longitude`: from -180 to 180

Example request:

```
GET /report?latitude=52.52&longitude=13.41
```

Example response (illustrative values, trimmed to one hourly entry; real values and recommendation texts will differ):

```json
{
  "latitude": 52.52,
  "longitude": 13.41,
  "current": {
    "time": "2026-12-12T14:00",
    "aqi": 32.0,
    "aqi_category": "Good",
    "temperature": 4.5,
    "uv_index": 0.3,
    "recommendations": ["Example recommendation text"]
  },
  "hourly": [
    {
      "time": "2026-12-12T00:00",
      "aqi": 28.0,
      "aqi_category": "Good",
      "temperature": 2.1,
      "uv_index": 0.0,
      "recommendations": ["Example recommendation text"]
    }
  ],
  "warnings": []
}
```

Notes on the response:

- `hourly` holds one entry per hour of data. Its entries have the same fields as `current`. Fields such as `time`, `aqi`, `temperature` and `uv_index` can be `null` when the data is missing. `aqi_category` is then `"Unknown"`.
- `warnings` is a list of messages. If only one of the two data sources (weather or air quality) fails, the response is still 200 and the problem is listed here, for example `"weather unavailable: FetchTimeoutError"`.
- `current` is `null` when the current local hour cannot be found in the data. A message in `warnings` explains why.

## Errors

Every error uses the same JSON shape:

```json
{
  "error": {
    "code": "invalid_coordinates",
    "message": "..."
  }
}
```

| Code | Status | Meaning |
| --- | --- | --- |
| `invalid_request` | 422 | A parameter is missing or is not a number. The message names the parameter. |
| `invalid_coordinates` | 422 | Latitude or longitude is outside the allowed range. |
| `upstream_timeout` | 504 | Both data services timed out. |
| `upstream_unavailable` | 502 | Both data services failed (not only by timeout). |
| `upstream_error` | 502 | A data service returned an unusable response. |
| `configuration_error` | 500 | A `SILENT_SIGNALS_*` environment variable has an invalid value. |

## Configuration

Settings are read from environment variables on each request. All are optional.

| Variable | Default | Allowed values |
| --- | --- | --- |
| `SILENT_SIGNALS_AIR_QUALITY_URL` | `https://air-quality-api.open-meteo.com/v1/air-quality` | URL starting with `http://` or `https://` |
| `SILENT_SIGNALS_WEATHER_URL` | `https://api.open-meteo.com/v1/forecast` | URL starting with `http://` or `https://` |
| `SILENT_SIGNALS_TIMEOUT_SECONDS` | `20` | number greater than 0 |
| `SILENT_SIGNALS_FORECAST_DAYS` | `1` | whole number from 1 to 7 |

An empty value counts as unset. An invalid value causes a `configuration_error` response.

PowerShell example (set the variable before starting the server):

```powershell
$env:SILENT_SIGNALS_TIMEOUT_SECONDS = "30"
uvicorn app.api:app --reload
```

## Live test

One test makes real requests to the Open-Meteo API. It is opt-in and skipped unless `RUN_LIVE_TESTS=1` is set. It calls the report pipeline directly, not the HTTP server.

PowerShell:

```powershell
$env:RUN_LIVE_TESTS = "1"; pytest -m live
```

## Project layout

```
app/
  api.py                FastAPI app: routes and error handlers
  pipeline.py           Runs the flow: fetch, normalize, analyze
  data_fetcher.py       Requests to Open-Meteo
  data_processor.py     Normalizes the raw responses into hourly records
  environment_engine.py Analyzes one hour
  classifier.py         AQI categories
  recommendations.py    Recommendation texts
  validation.py         Coordinate checks
  models.py             Pydantic models for the report and errors
  config.py             Settings from environment variables
  errors.py             Error types
  constants.py          Shared constants
  dataset_generator.py  Offline tooling: builds the scenario dataset
  split_dataset.py      Offline tooling: splits the dataset
data/                   CSV files used by the dataset scripts
tests/                  Offline tests, plus the opt-in live test
  fixtures/             Saved Open-Meteo responses used by the tests
```

## Notes and limitations

- The API has no authentication and no CORS configuration.
- There is no caching or rate limiting. Each `/report` request makes two requests to Open-Meteo (weather and air quality).
- All data comes from Open-Meteo.
