# Silent Signals

**Know when to step outside.**

Silent Signals is an adaptive environmental intelligence platform developed for Rack It Up 2026. It helps people make informed outdoor activity decisions using location-based air quality and weather data.

## Live deployment

- [Launch Silent Signals](https://silent-signals-frontend.onrender.com)
- [Backend API](https://silent-signals-api-hlze.onrender.com)
- [API Documentation](https://silent-signals-api-hlze.onrender.com/docs)

Hosted on Render. The first request may take longer due to free-tier cold starts.

## Key features

- Dynamic city search using Open-Meteo Geocoding API
- Custom coordinates and device geolocation
- Current AQI and US AQI classification
- Temperature and UV index monitoring
- Interactive hourly AQI forecast
- Best and worst forecast hours based on AQI
- Outdoor activity guidance
- Responsive environmental dashboard with a Botanical Editorial theme
- Handling of missing readings and service failures

## Technology stack

| Component | Technology |
| --- | --- |
| Frontend | HTML, CSS, JavaScript |
| Backend | Python, FastAPI |
| Environmental data | Open-Meteo |
| Testing | Pytest, JavaScript |
| Deployment | Render |

## Verification status

Verified on 13 December 2026:

- 1,581 automated tests passed, 9 skipped, zero failures.
- All five deployment verification checks passed.
- Local and deployed Mumbai reports loaded successfully.

The deployed recommendation engine is rules-based. Contextual AI and model adaptation remain separate research initiatives.

## How it works

1. The browser page (or any HTTP client) sends `GET /report?latitude=...&longitude=...` to the API.
2. The API checks the coordinates (latitude -90 to 90, longitude -180 to 180).
3. The API fetches weather data and air-quality data from Open-Meteo, one request after the other.
4. The raw responses are normalized into hourly records (`app/data_processor.py`).
5. For each hour, the AQI is classified into a US AQI category and recommendations are chosen by fixed rules (see [Methodology](#methodology)).
6. The API returns one JSON report: the current hour, the hourly list and any warnings.

## Architecture

- Frontend app: static files in `frontend/` (HTML, CSS and JavaScript, no build step). It calls the API from the browser.
- API app: the FastAPI service in `app/`. It holds no state between requests.
- Open-Meteo: the only external data source (weather and air quality).
- There is no database. Nothing is stored, and each request fetches fresh data.

## Methodology

The recommendations are produced by fixed rules. They are rules-based, not machine-learned. The thresholds below are copied from `app/classifier.py` and `app/recommendations.py`.

AQI categories (US AQI, `app/classifier.py`):

| AQI | Category |
| --- | --- |
| 0 to 50 | Good |
| 51 to 100 | Moderate |
| 101 to 150 | Unhealthy for Sensitive Groups |
| 151 to 200 | Unhealthy |
| 201 to 300 | Very Unhealthy |
| above 300 | Hazardous |
| missing or invalid | Unknown |

The comparisons in the code are `aqi <= 50`, `<= 100`, `<= 150`, `<= 200` and `<= 300`. A reading counts as valid only if it is a finite number from 0 to 500; otherwise it is treated as missing.

Recommendations (`app/recommendations.py`). Each hour gets the following messages, in this order:

1. One air-quality message that matches the category (always present).
2. One temperature message, if any applies:
   - temperature of 35 or more: "Stay hydrated and avoid strenuous outdoor activity during hotter periods."
   - temperature of 15 or less: "Consider carrying an extra layer of clothing."
   - temperature missing or invalid: "Temperature information is currently unavailable."
   - between 15 and 35 (exclusive): no temperature message.
3. One UV message, if any applies:
   - UV index of 6 or more: "Use sun protection when spending time outdoors."
   - UV index missing or invalid: "UV information is currently unavailable."
   - below 6: no UV message.

Valid temperature readings are -90 to 60 degrees Celsius and valid UV readings are 0 to 20. These two ranges are assumptions that only reject sensor garbage (see `app/validation.py`).

Status of AI features:

- Contextual AI integration is deferred. The API does not call any AI model, and no AI model influences the report.
- Model adaptation datasets and an evaluation framework exist as research artifacts in the repository (`adaption_pilot_training.jsonl`, `silent_signals_contextual_v1.jsonl` and `phase_d/`), but no successfully trained or validated adapted model has been established. This project makes no claim that it was trained, validated or is better than the rules above, and the API does not use it.

## Contents

- [How it works](#how-it-works)
- [Architecture](#architecture)
- [Methodology](#methodology)
- [Setup](#setup)
- [Run the tests](#run-the-tests)
- [Run the server](#run-the-server)
- [Run the frontend locally](#run-the-frontend-locally)
- [Endpoints](#endpoints)
- [Errors](#errors)
- [Logging](#logging)
- [Configuration](#configuration)
- [Running in production](#running-in-production)
- [Project layout](#project-layout)
- [Notes and limitations](#notes-and-limitations)
- [Further documents](#further-documents)

## Setup

Python 3.11 and Python 3.12 are supported. The offline test suite passes on both locally (3.11.9 and 3.12.10) and in CI on GitHub Actions (see [Continuous integration](#continuous-integration)). From the repository root (a virtual environment is recommended):

```
pip install -r requirements.txt
```

This installs what is needed to run the server. To run the tests or the dataset scripts, install the development requirements instead (they include `requirements.txt`):

```
pip install -r requirements-dev.txt
```

Note: the dependency versions in both files are lower bounds. The CI job `lowest-bounds` installs the exact lower-bound versions listed in `constraints-lowest.txt` into a clean environment and runs the offline tests on Python 3.11. It passes (see [Continuous integration](#continuous-integration)). One bound is stricter than the requirements files say: FastAPI 0.100.0 excludes Pydantic 2.0.0 and 2.0.1, so that job uses Pydantic 2.0.2, while `requirements.txt` still says `pydantic>=2.0`. The local Python 3.12.10 run used the newest compatible versions resolved by pip (fastapi 0.168.0, starlette 1.10.0, pydantic 2.14.4, requests 2.34.2, pytest 9.2.0, httpx 0.29.0), not the lower bounds, and the regular CI jobs also resolve the newest versions.

## Run the tests

From the repository root:

```
python -m pytest
```

or just `pytest`. `pytest.ini` sets `testpaths = tests`, so this runs the `tests/` directory. The command `python -m pytest phase_d tests` also runs the research tests in `phase_d/`. That directory is tracked in the repository but is not included in the default test suite. The tests run offline and need no network access. The live tests (see [Live tests](#live-tests)) are skipped by default.

### Network guard

Every ordinary test runs under a network guard (`tests/network_guard.py`, installed automatically by `tests/conftest.py`):

- A test cannot reach any non-loopback address with `requests`, `httpx`, `urllib3`, `http.client`, `urllib` or raw sockets. Connections to `localhost` (127.0.0.0/8, `::1`) still work, so tests can start a local server.
- A blocked attempt fails the test, even if the application caught the error. The test then reports which client tried to reach which host.
- Limit: clients built on C extensions with their own sockets (for example `grpcio` or `pyzmq`) cannot be blocked by Python-level patching. The project imports none of them, and `tests/test_no_unguarded_clients.py` scans the imports and fails if a new network client appears.
- Tests marked `live` are not guarded (see below).

### Test inventory

| Test file | What it fakes | Real network |
| --- | --- | --- |
| `test_classifier.py`, `test_data_processor.py`, `test_environment_engine.py`, `test_errors.py`, `test_recommendations.py`, `test_validation.py`, `test_config.py` | Nothing. Pure unit tests (`test_config.py` sets environment variables). | no |
| `test_data_fetcher.py` | `requests.get` is replaced by a fake. | no |
| `test_pipeline.py`, `test_models.py` | The fetch functions in `app/data_fetcher.py` are replaced. | no |
| `test_api.py`, `test_api_errors.py`, `test_api_logging.py`, `test_api_startup.py` | The pipeline function is replaced. `test_api.py` and `test_api_startup.py` also make `requests.get` fail if it is called. | no |
| `test_api_flow.py`, `test_api_integration.py`, `test_integration_http.py` | Only `requests.get` (through `tests/http_fakes.py`, which returns the saved responses in `tests/fixtures/`). `test_api_flow.py` and `test_api_integration.py` also wrap the pipeline function to fix the clock. | no |
| `test_api_golden.py` | Same as above: `requests.get` with the saved responses, fixed clock. Compares the golden report and the contract snapshot. | no |
| `test_network_guard.py` | Nothing is faked. Uses a small HTTP server on 127.0.0.1 and unroutable or reserved targets, which the guard blocks before any DNS or socket work. | no |
| `test_no_unguarded_clients.py` | Nothing. Scans the imports of `app/` and `tests/`. | no |
| `test_live_support.py` | Tests the live helpers (`tests/live_support.py`) with a fake `real_get`. | no |
| `test_live_smoke.py`, `test_live_api.py` | Nothing. They call the real Open-Meteo API. | only with `RUN_LIVE_TESTS=1` |

Helper files (not tests): `conftest.py` (shared setup, network guard, live skip), `http_fakes.py` (fake `requests.get`), `network_guard.py`, `live_support.py`.

The only live tests are `tests/test_live_smoke.py` and `tests/test_live_api.py`.

### Live tests

The live tests call the real Open-Meteo API. They are skipped unless `RUN_LIVE_TESTS=1` is set. PowerShell:

```powershell
$env:RUN_LIVE_TESTS = "1"; pytest -m live
```

- Budget: at most four Open-Meteo requests per run (two from `test_live_smoke.py` and two from `test_live_api.py`, which sends one `/report` request that makes two upstream calls). The code refuses to make a fifth call.
- There are no retries.
- Each outcome carries one of two labels:
  - `INFRASTRUCTURE FAILURE`: the test is skipped. Cause: a connection error, a timeout, or HTTP 429, 502, 503 or 504 from Open-Meteo.
  - `APPLICATION FAILURE`: the test fails. Cause: any other error, an unexpected response structure, or a bug in the API.
- The live tests are never run in CI.

### Golden report and contract snapshot

`tests/test_api_golden.py` compares the application with two saved files in `tests/fixtures/`:

- `report_golden.json` protects the content of the `/report` response (values, categories, recommendation texts, warnings).
- `contract_snapshot.json` protects the API contract (paths, status codes, parameters, model names, field names, error codes).

After a deliberate change of the report content or the API contract, regenerate them (PowerShell) and review the `git diff` before you commit:

```powershell
$env:UPDATE_SNAPSHOTS = "1"; pytest tests/test_api_golden.py; Remove-Item Env:UPDATE_SNAPSHOTS
```

Details are in [tests/fixtures/README.md](tests/fixtures/README.md). Do not edit the two files by hand.

## Run the server

From the repository root:

```
uvicorn app.api:app --reload
```

The server listens on `http://127.0.0.1:8000` by default. Interactive documentation is at `http://127.0.0.1:8000/docs`, and the OpenAPI schema is at `http://127.0.0.1:8000/openapi.json`. `--reload` is for development only (see [Running in production](#running-in-production)).

## Run the frontend locally

The frontend is static, so any static file server works. Use two terminals from the repository root.

Terminal 1: start the API and allow the frontend's origin (PowerShell):

```powershell
$env:SILENT_SIGNALS_CORS_ORIGINS = "http://localhost:5500"
uvicorn app.api:app --reload
```

Terminal 2: serve the frontend:

```
python -m http.server 5500 --directory frontend
```

Then:

1. Edit `frontend/config.js` so it reads `const API_BASE_URL = "http://127.0.0.1:8000";`. The committed configuration points to the deployed Render backend. Restore the production URL before committing. `config.js` holds no secrets. A trailing slash in the value is ignored.
2. Open `http://localhost:5500` in a browser. Search for a city, use your current location, or enter coordinates manually, then select Get report.

The origin in `SILENT_SIGNALS_CORS_ORIGINS` must match the address in the browser exactly (scheme, host and port), so `http://localhost:5500` and `http://127.0.0.1:5500` are different origins. Do not commit a local `API_BASE_URL` change you only made for a rehearsal.

## Endpoints

### `GET /health`

Returns `{"status": "ok"}`. It does not call Open-Meteo and does not read the settings.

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

Every error response uses the same JSON shape, including unknown paths and wrong methods:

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
| `configuration_error` | 500 | A `SILENT_SIGNALS_*` environment variable has an invalid value. The message is the fixed text "The server is not configured correctly." |
| `not_found` | 404 | The path does not exist. The message is the fixed text "Not Found". |
| `method_not_allowed` | 405 | The path exists but not for this HTTP method. The message is "Method Not Allowed", and the `Allow` header is kept. |
| `http_error` | varies | Any other HTTP error raised by the framework. The status is the original one, and the message is the standard text for that status. |
| `internal_error` | 500 | An unexpected error. The message is the fixed text "An internal error occurred." |

Error messages never contain stack traces or internal details such as exception text or upstream URLs. Details go to the server log (see [Logging](#logging)).

## Logging

The application does not configure logging. Handlers and levels are set by the server (for example `uvicorn --log-level`). The application logger is named `silent_signals.api`.

Each failure is logged exactly once:

- Configuration errors, upstream errors and response-model mismatches are logged by the application at ERROR level, with the traceback.
- Unexpected exceptions are not logged by the application's error handler. The server logs them (uvicorn prints the traceback).
- A report with warnings is logged at WARNING level, with the list of warnings.
- Client errors (invalid input, unknown paths) and clean reports are not logged by the application.

If no logging is configured, WARNING and ERROR records from the application appear on stderr through Python's last-resort handler. INFO records are not shown.

If a `SILENT_SIGNALS_*` setting is invalid, the server does not start. The startup traceback names the variable.

## Configuration

Settings are read from environment variables. All are optional. The request path reads them on each request, and the server also reads them once at startup (see [Running in production](#running-in-production)).

| Variable | Default | Allowed values |
| --- | --- | --- |
| `SILENT_SIGNALS_AIR_QUALITY_URL` | `https://air-quality-api.open-meteo.com/v1/air-quality` | URL starting with `http://` or `https://` |
| `SILENT_SIGNALS_WEATHER_URL` | `https://api.open-meteo.com/v1/forecast` | URL starting with `http://` or `https://` |
| `SILENT_SIGNALS_TIMEOUT_SECONDS` | `20` | number greater than 0 |
| `SILENT_SIGNALS_FORECAST_DAYS` | `1` | whole number from 1 to 7 |
| `SILENT_SIGNALS_CORS_ORIGINS` | unset (CORS off) | comma-separated list of browser origins, each starting with `http://` or `https://`, with no path, query or fragment. `*` is rejected. |

An empty value counts as unset. An invalid value stops the server at startup, and causes a `configuration_error` response if it becomes invalid while the server runs.

### CORS

CORS lets a browser page served from another origin (for example the frontend) call the API. It is off by default: if `SILENT_SIGNALS_CORS_ORIGINS` is unset or empty, no CORS headers are sent. When it is set, the API allows only the listed origins, only the methods `GET` and `OPTIONS`, and no credentials. Surrounding spaces and one trailing slash on an entry are removed, and duplicates are dropped. Example: `SILENT_SIGNALS_CORS_ORIGINS=http://localhost:5500,https://app.example.com`.

PowerShell example (set the variable before starting the server):

```powershell
$env:SILENT_SIGNALS_TIMEOUT_SECONDS = "30"
uvicorn app.api:app --reload
```

## Running in production

These steps describe how the service is run. They are not a claim that it is ready for production use: see [PROJECT_STATUS.md](PROJECT_STATUS.md) for what has and has not been verified.

Run without `--reload`:

```
uvicorn app.api:app --host 0.0.0.0 --port 8000
```

- Workers: you can start several worker processes, for example `--workers 4`. Each worker makes its own requests to Open-Meteo. There is no shared cache.
- Environment variables: set the `SILENT_SIGNALS_*` variables (see [Configuration](#configuration)) in the process environment. No `.env` file is read.
- Startup validation: the settings are checked once when the server starts. An invalid value stops the startup. `/health` is a liveness check only: it does not read the settings and does not call Open-Meteo.
- Latency: one `/report` request makes two Open-Meteo requests, one after the other. The worst case is about twice `SILENT_SIGNALS_TIMEOUT_SECONDS` (40 seconds with the default of 20). A reverse proxy in front of the server needs a timeout longer than that.

### Docker

A `Dockerfile` exists. It uses `python:3.12-slim` by default through the build argument `PYTHON_VERSION` (Python 3.11 stays selectable with `--build-arg PYTHON_VERSION=3.11`). The image runs as a non-root user, has a health check on `/health`, and contains no secrets and no `SILENT_SIGNALS_*` values. `.dockerignore` keeps tests, data, git files and `.env` files out of the build.

The commands to build and run it:

```
docker build -t silent-signals .
docker run --rm -p 8000:8000 -e SILENT_SIGNALS_TIMEOUT_SECONDS=30 silent-signals
```

Verified once, locally (2026-12-12, Docker Desktop on Windows, `main` at `f3bda4b`). The full results are in [PROJECT_STATUS.md](PROJECT_STATUS.md#docker-image-verification). In short:

- The image built from this `Dockerfile`. Base image: `python:3.12-slim` resolved to `sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016` (Python 3.12.16). The built image had the digest `sha256:a875659b21b45e8a96264a90401978cd1545a07f0673d2474d45bed7594e7754`. It was removed after the check, and a rebuild can differ, because `pip` resolves the newest dependency versions at build time.
- The container ran as the non-root user `appuser` (uid 999) and Docker reported it as `healthy`. `/health` returned 200, and the checked error cases (`invalid_coordinates`, `invalid_request`, `not_found`, `method_not_allowed`) returned the documented statuses. Starting it with an invalid `SILENT_SIGNALS_TIMEOUT_SECONDS` stopped it with exit code 3 and an error that names the variable.
- Not verified: `/report` with valid coordinates through the container, publishing the image to a registry, TLS, load testing and authentication.
- That build, made before the fix, also showed that `.dockerignore` did not exclude nested `__pycache__` folders, so stale `.pyc` files from a local working tree were copied into the image. Pull request #6 (merge commit `319c451`) fixed this on `main`: `.dockerignore` now uses `**/__pycache__` and `**/*.pyc`. The image check described above was done before that fix.

### Continuous integration

`.github/workflows/ci.yml` runs on pushes to `main` and on pull requests. It has two jobs:

- `test`: installs `requirements-dev.txt` and runs the offline tests (`python -m pytest -rs`) on Python 3.11 and on Python 3.12. It is a matrix of two jobs: `test (3.11)` and `test (3.12)`.
- `lowest-bounds`: runs the same tests on Python 3.11 with the lowest allowed dependency versions (`constraints-lowest.txt`). It is non-blocking (`continue-on-error`).

The workflow has run seven times so far: twice on pull request #3, once each on pull requests #4 and #5, and once for each of the three merges into `main`. In the latest run on `main` (run #7, commit `f3bda4b`), all three checks passed: `test (3.11)`, `test (3.12)` and `lowest-bounds`. The first `lowest-bounds` run failed, because `constraints-lowest.txt` pinned Pydantic 2.0.0, which FastAPI 0.100.0 excludes. The pin was changed to 2.0.2, and the job has passed in every later run.

No job runs the live tests: the workflow sets `RUN_LIVE_TESTS` to `0` and has no live job. The workflow does not build the Docker image.

## Project layout

```
app/
  api.py                FastAPI app: routes, error handlers, startup check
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
frontend/               Static web page: index.html, styles.css, config.js, app.js
data/                   CSV files used by the dataset scripts
tests/                  Offline tests, plus the opt-in live tests
  conftest.py           Shared setup: network guard, live-test skip
  network_guard.py      The network guard
  http_fakes.py         Fake requests.get that returns saved responses
  live_support.py       Helpers for the live tests (budget, failure labels)
  fixtures/             Saved Open-Meteo responses, golden report, contract snapshot
Dockerfile              Image for the API (built and run once locally, see Docker)
.dockerignore           Files kept out of the Docker build
.github/workflows/ci.yml  CI workflow (tests on Python 3.11 and 3.12, lowest-bounds job)
constraints-lowest.txt  Lowest dependency versions, used by one CI job
pytest.ini              pytest settings and markers
requirements.txt        Runtime dependencies
requirements-dev.txt    Runtime plus test dependencies
```

## Notes and limitations

- The API has no authentication. Anyone who can reach it can call it.
- CORS is configurable through `SILENT_SIGNALS_CORS_ORIGINS` and is off by default (see [CORS](#cors)).
- There is no database. Nothing is stored.
- The recommendations are rules-based. Contextual AI integration is deferred, and model adaptation remains experimental and is not integrated (see [Methodology](#methodology)).
- The temperature and UV validity ranges are assumptions (see [Methodology](#methodology)).
- The frontend is a responsive single-page dashboard with no build step and automated JavaScript test harnesses. Its `API_BASE_URL` is edited by hand in `frontend/config.js`.
- There is no caching or rate limiting. Each `/report` request makes two requests to Open-Meteo (weather and air quality).
- All data comes from Open-Meteo. Check Open-Meteo's terms of use for your use case.
- The API has no versioning.
- The live deployment was checked with header-level requests. The operator also opened the live page in a real browser on 2026-12-13 and observed a successful report, but no screenshot or console capture was recorded. The free plan has cold starts.
- The project has not been declared ready for production use. The checks that have not been done (for example registry deployment, TLS, load testing and authentication) are listed in [PROJECT_STATUS.md](PROJECT_STATUS.md#not-verified).
- City search sends the entered city name to the Open-Meteo Geocoding API. Device geolocation requires browser permission.

## Further documents

- [DEPLOYMENT.md](DEPLOYMENT.md): how to deploy and verify the API and the frontend.
- [HANDOFF.md](HANDOFF.md): current status, outstanding decisions and blocked items.
- [PROJECT_STATUS.md](PROJECT_STATUS.md): what has and has not been verified.
