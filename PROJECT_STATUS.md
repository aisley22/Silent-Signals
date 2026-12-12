# Project status

Status of Silent Signals after Phases A, B and C. Everything below was checked against the repository, the test runs and the GitHub Actions results listed in [Verification](#verification). Items that were not run or not verified are listed in [Not verified](#not-verified) and [Outstanding limitations](#outstanding-limitations).

- Date of this snapshot: 2026-12-12
- Baseline: `main` at `d555361` (merge of PR #4), clean working tree, identical to `origin/main`
- How to run and use the project: see [README.md](README.md)

## Summary

| Area | State |
| --- | --- |
| Offline test suite | 731 passed, 8 skipped, 0 failed (local run on `main`) |
| CI (GitHub Actions) | `test (3.11)`, `test (3.12)` and `lowest-bounds` all pass on `main` (run #5) |
| Live API tests | Opt-in. Written, never run |
| Docker image | `Dockerfile` exists. Never built or tested |
| Golden report | Covers only "Good" air-quality hours |

## Milestones

| Phase | Pull request | Merge commit | What it delivered |
| --- | --- | --- | --- |
| A | #1 `feat/recommendation-validation` | `83de26c` | Recommendation validation and hardening of the core pipeline, configuration, typed report models, HTTP-level integration tests, an opt-in live smoke test |
| B | #2 `feat/fastapi-api` | `bb1b823` | FastAPI application with `/health` and `/report`, API error models, API tests, README |
| C | #3 `feat/e2e-integration-readiness` | `bc34cc2` | Network guard for tests, consistent error responses, startup configuration check, real-endpoint flow tests, golden report and contract snapshot, live tests with failure classification, Dockerfile, CI workflow, README update |
| (docs) | #4 `docs/readme-verified-ci` | `d555361` | README updated to the verified CI state |

### Phase A (PR #1)

- Central validation of AQI, temperature, UV and coordinates (`app/validation.py`). Invalid readings become "unavailable", invalid coordinates raise `InvalidCoordinatesError`.
- Category-driven AQI recommendations for all seven categories, including Moderate (`app/recommendations.py`).
- A fixed record schema from the data processor, safe handling of `None`, empty and malformed input (`app/data_processor.py`).
- Typed errors (`app/errors.py`), field names in one place (`app/constants.py`).
- Fetcher with typed errors for timeouts, HTTP errors, connection failures and malformed responses, including the API's error reason (`app/data_fetcher.py`).
- Pipeline `get_environment_report` with partial-failure handling and current-hour selection (`app/pipeline.py`).
- Settings with environment-variable overrides (`app/config.py`) and Pydantic report models (`app/models.py`).
- Two saved real Open-Meteo responses used as fixtures, and HTTP-level integration tests built on them.
- The tracked `__pycache__` files were removed from version control.

### Phase B (PR #2)

- `app/api.py`: `GET /health` and `GET /report?latitude=&longitude=`.
- `ErrorDetail` and `ErrorResponse` models and the error envelope for the first six error codes.
- API tests with a faked pipeline, and with `requests.get` replaced.
- The first README.

### Phase C (PR #3)

- A network guard: ordinary tests cannot reach non-loopback addresses with any of the clients in the project's environment (`requests`, `httpx`, `urllib3`, `http.client`, `urllib`, raw sockets). A blocked attempt fails the test even if the code caught the error.
- Every error response uses one JSON envelope, including unknown paths, wrong methods and unexpected errors. Four new codes: `not_found`, `method_not_allowed`, `http_error`, `internal_error`.
- The server checks the settings at startup, so an invalid `SILENT_SIGNALS_*` value stops it from starting.
- Tests that prove `/report` runs the real pipeline with only `requests.get` replaced.
- A golden report and an OpenAPI contract snapshot.
- Opt-in live tests that separate infrastructure failures (skipped) from application failures (failed), with a budget of four upstream requests.
- A `Dockerfile` and a GitHub Actions workflow.
- A date-dependent defect in two new tests was found by the first Python 3.12 verification attempt and fixed before the commits.

## Architecture

Pure Python 3.11/3.12 service, one external data source (Open-Meteo), no database, no authentication.

### Modules (`app/`)

| Module | Responsibility |
| --- | --- |
| `api.py` | FastAPI app: routes, error handlers, startup check, logging of failures |
| `pipeline.py` | `get_environment_report(latitude, longitude, now=None)`: validate, fetch, normalize, analyze, select the current hour |
| `data_fetcher.py` | Two blocking `requests` calls (air quality, weather), mapped to typed errors |
| `data_processor.py` | Merges both responses into hourly records with a fixed set of fields |
| `environment_engine.py` | Analyzes one hourly record |
| `classifier.py` | US AQI category from an AQI value |
| `recommendations.py` | Recommendation texts from AQI category, temperature and UV |
| `validation.py` | Valid ranges for readings and coordinates |
| `config.py` | Settings from environment variables |
| `models.py` | Pydantic models: `HourlyAnalysis`, `EnvironmentReport`, `ErrorDetail`, `ErrorResponse` |
| `errors.py` | Error classes |
| `constants.py` | Open-Meteo field names |
| `dataset_generator.py`, `split_dataset.py` | Offline tooling for the scenario CSVs in `data/`. Not used by the API or the tests |

### Data flow

1. `GET /report` parses `latitude` and `longitude`. The pipeline validates the coordinates before any request (range check in one place).
2. The air-quality and weather requests are made one after the other.
3. If one source fails, the report is still returned (HTTP 200) and the failure is listed in `warnings`. If both fail, the API answers 504 when both timed out and 502 otherwise.
4. The processor merges both responses by timestamp. Missing values stay `None`.
5. Each hourly record is analyzed: validated AQI, category, temperature, UV and recommendations.
6. The current hour is chosen from the time zone offset in the Open-Meteo response and the current time. If the hour is not in the data, `current` is `null` and `warnings` says why.
7. The report is returned as `EnvironmentReport`.

### Rules in the code (as of this snapshot)

- AQI categories: Good up to 50, Moderate up to 100, Unhealthy for Sensitive Groups up to 150, Unhealthy up to 200, Very Unhealthy up to 300, Hazardous above that, Unknown for missing or invalid values.
- Temperature recommendations: at or above 35 (hydration), at or below 15 (extra layer). UV recommendation: at or above 6.
- Valid ranges: AQI 0 to 500, temperature -90 to 60, UV 0 to 20, latitude -90 to 90, longitude -180 to 180.

### API

| Endpoint | Behavior |
| --- | --- |
| `GET /health` | `{"status": "ok"}`. No settings, no upstream call |
| `GET /report` | Environment report. Declared responses: 200, 422, 500, 502, 504 |

Error codes (all in one envelope `{"error": {"code", "message"}}`): `invalid_request` (422), `invalid_coordinates` (422), `configuration_error` (500), `upstream_timeout` (504), `upstream_unavailable` (502), `upstream_error` (502), `not_found` (404), `method_not_allowed` (405), `http_error` (varies), `internal_error` (500). Messages for the framework and unexpected errors are fixed texts and never contain stack traces or exception text.

### Configuration

Four optional environment variables, with defaults: `SILENT_SIGNALS_AIR_QUALITY_URL`, `SILENT_SIGNALS_WEATHER_URL`, `SILENT_SIGNALS_TIMEOUT_SECONDS` (20), `SILENT_SIGNALS_FORECAST_DAYS` (1, allowed 1 to 7). No `.env` file is read.

### Tests (`tests/`)

- 23 test files and four helper modules (`conftest.py`, `http_fakes.py`, `network_guard.py`, `live_support.py`).
- Pure unit tests, tests with the pipeline replaced, tests with only `requests.get` replaced (saved real responses in `tests/fixtures/`), golden and contract tests, network-guard tests, and opt-in live tests. The README has a table of what each file fakes.
- `pytest.ini` sets `pythonpath = .`, so both `pytest` and `python -m pytest` work, and registers the markers `live` and `expects_blocked_network`.

### Dependencies

- Runtime: `requests`, `pydantic`, `fastapi`, `uvicorn`, all with lower bounds only (`requirements.txt`).
- Development: `pytest`, `httpx`, `pandas` (`requirements-dev.txt`). `pandas` is used only by the dataset scripts.

## Verification

### Offline test suite

Run on `main` at `d555361`, Python 3.11.9, `RUN_LIVE_TESTS` not set:

| Command | Result |
| --- | --- |
| `python -B -m pytest -p no:cacheprovider -q -rs --strict-markers` | 731 passed, 8 skipped, 0 failed, no warnings |

The 8 skips are 6 tests in `tests/test_live_api.py` and 1 in `tests/test_live_smoke.py` (both need `RUN_LIVE_TESTS=1`), and 1 AF_UNIX test in `tests/test_network_guard.py` that this Windows Python build cannot run.

Earlier runs on the Phase C branch gave the same 731 passed and 8 skipped with Python 3.12.10 in a throwaway virtual environment (three runs, one with `ResourceWarning` and unraisable-exception warnings treated as errors). On Python 3.11.9, a simulated clock (three fixed dates plus the real date) gave the same result and confirmed that no test depends on the date. In a throwaway Python 3.11.9 environment with the lowest dependency versions the suite gave 731 passed, 8 skipped and one warning from Starlette 0.27 itself.

### GitHub Actions

The workflow `.github/workflows/ci.yml` runs on pushes to `main` and on pull requests. It has the jobs `test (3.11)`, `test (3.12)` and `lowest-bounds` (Python 3.11, dependency versions from `constraints-lowest.txt`, non-blocking). `RUN_LIVE_TESTS` is set to `0`.

| Run | Event | Commit | test (3.11) | test (3.12) | lowest-bounds |
| --- | --- | --- | --- | --- | --- |
| #1 | PR #3 | `b2da4a3` | pass | pass | **fail** (Pydantic 2.0.0 is excluded by FastAPI 0.100.0) |
| #2 | PR #3 | `56ae733` | pass | pass | pass |
| #3 | push to `main` | `bc34cc2` | pass | pass | pass |
| #4 | PR #4 | `d84416e` | pass | pass | pass |
| #5 | push to `main` | `d555361` | pass | pass | pass |

The lowest-bounds failure was fixed in `56ae733` by pinning Pydantic 2.0.2 in `constraints-lowest.txt`. The lowest versions that pass are: requests 2.27.0, pydantic 2.0.2, fastapi 0.100.0, uvicorn 0.23.0, pytest 7.0.0, httpx 0.24.0.

### Repository state

`main` is `d555361`, level with `origin/main`. History has four merge commits (PR #1 to #4). The branches of PRs #1 to #4 were deleted on GitHub after merging (checked with git ls-remote).

## Not verified

- **Live API tests.** `tests/test_live_smoke.py` and `tests/test_live_api.py` are opt-in (`RUN_LIVE_TESTS=1`) and have never been executed. Their failure classification and request budget are tested offline only. Real Open-Meteo requests so far: one request per endpoint to capture the saved fixtures, and a few unplanned requests from an inspection script during Phase C. That script returned a complete real response for one coordinate pair, but it was not a test and is not counted as verification.
- **Docker image.** The `Dockerfile` (default base `python:3.12-slim`, 3.11 selectable) and `.dockerignore` have never been built or run. The README marks the Docker commands as not yet verified.
- **A running server against the real API.** The server was started once on localhost for requests that make no upstream call (`/health`, `/docs`, `/openapi.json`, invalid coordinates). `/report` with valid coordinates through a running server has not been checked.
- **Python versions other than 3.11 and 3.12.**
- **Operating systems other than Windows (local) and Ubuntu (CI).**

## Outstanding limitations

Product and operations:

- No authentication, no CORS configuration, no caching, no rate limiting. Each `/report` request makes two Open-Meteo requests.
- The two upstream requests are sequential, so the worst case is about twice `SILENT_SIGNALS_TIMEOUT_SECONDS` (40 seconds with the default).
- No personalization: recommendations depend only on AQI, temperature and UV. Wind, humidity, precipitation and pollutants are fetched but not used.
- No API versioning, metrics or readiness endpoint. `/health` is a liveness check only.
- All data comes from Open-Meteo. Its terms of use have not been reviewed for any specific use.
- Logging is not configured by the application (the server decides). With no configuration, only WARNING and ERROR records are shown.

Tests and tooling:

- **The golden report covers only "Good" hours**, because the saved fixtures contain only Good air quality. The recommendation texts of the other six categories are covered by unit tests, not through the API response. Suggested follow-up: a second golden report from a synthetic payload that covers every category.
- The suite takes about 9 to 15 seconds, mostly because of the network-guard tests (local test servers shut down in 0.5 seconds each) and imports. The polling interval was deliberately left unchanged to protect the guard.
- The AF_UNIX guard test is skipped on Windows. CI on Ubuntu is expected to run it, but the CI summary was not read to confirm that.
- A Python-level guard cannot block clients built on C extensions (`grpcio`, `pyzmq`). Neither is imported by the project. A test fails if a new network client is imported.
- `pytest.ini` hides one Starlette warning about `httpx` in its `TestClient`. Moving to `httpx2` would need a dependency change.
- The dataset scripts and the CSVs in `data/` were not changed by any phase. The original audit found that the generated scenarios use only three temperature values and that their expected labels come from the classifier itself. Neither point has been addressed.

Configuration and repository:

- `requirements.txt` says `pydantic>=2.0`, but FastAPI 0.100.0 excludes Pydantic 2.0.0 and 2.0.1. The effective lowest working version is 2.0.2.
- Dependency bounds are lower bounds only. There is no lock file.
- Two commit messages on `main` (`8f79239`, `6132eef`) start with an invisible byte-order mark. Removing it would need a history rewrite of `main` and is not planned.
- There is no `.gitattributes`. With `core.autocrlf=true` on the development machine, some working files use CRLF locally while the committed files use LF.

## Reproducing the verification

From the repository root, with `pip install -r requirements-dev.txt`:

```
python -m pytest -rs
```

Expected on Python 3.11 or 3.12: 731 passed, 8 skipped (the AF_UNIX test runs on platforms that support it). To run the live tests, which make at most four real Open-Meteo requests, see the Live tests section of the README.