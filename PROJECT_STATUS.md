# Project status

Status of Silent Signals after Phases A, B and C. Everything below was checked against the repository, the test runs and the GitHub Actions results listed in [Verification](#verification). Items that were not run or not verified are listed in [Not verified](#not-verified) and [Outstanding limitations](#outstanding-limitations).

- Date of the Phase A to C snapshot: 2026-12-12. Updated 2026-12-13 for the deployment, the dashboard and the redesign.
- Current state: `main` at `d246fa7`, equal to `origin/main` when checked, and served by production (see [Deployment and finalization phase](#deployment-and-finalization-phase)). The Phase A to C sections below describe `f3bda4b` (merge of PR #5, which added this file) and were not re-measured.
- Verification results were added on 2026-12-12: the offline suite re-run on `f3bda4b`, CI runs #6 and #7, and a one-time local Docker build and run (see [Docker image verification](#docker-image-verification))
- How to run and use the project: see [README.md](README.md)
- The snapshot above and the tables below describe the state after Phases A to C. The phase added afterwards is described in [Deployment and finalization phase](#deployment-and-finalization-phase). Test counts in the older sections are historical. Current counts are in [Deployment and finalization phase](#deployment-and-finalization-phase).

## Deployment and finalization phase

Work for this phase was done on the branch `feat/deployment-and-finalization` and merged to `main` as PR #9 (`5fb03f3`). The frontend `config.js` update (`92ddd5d`) followed.

**Deployed on Render. Production serves repository HEAD `d246fa7` (`d246fa7244b9ea9df1f280030d51ff9045effd16`; served `index.html`, `app.js`, `styles.css`, `config.js` and `favicon.svg` match the CRLF-normalized files at that commit, and `favicon.svg` returns 200 `image/svg+xml`; checked 2026-12-13). `f9d56c1` was the previous deployed revision.** Backend: https://silent-signals-api-hlze.onrender.com. Frontend: https://silent-signals-frontend.onrender.com. The Operator set `SILENT_SIGNALS_CORS_ORIGINS` to the frontend URL in the Render dashboard. `scripts/verify_deployment.py` gave 5 PASS (exit 0). A preflight with the frontend origin returned 200 with the origin echoed, `GET, OPTIONS` allowed and no credentials header; a disallowed origin returned 400 with no allow-origin. `/report` for 52.52, 13.41 returned 200 with 24 hourly entries and 0 warnings in about 1.6 s. Invalid input returned the expected 422 and 404 envelopes without stack traces or paths. There is no database. Full evidence is in [HANDOFF.md](HANDOFF.md#deployment-evidence).

Real-browser check of the OLD site, observed manually by the operator (not captured): On 2026-12-13, before the redesign, the operator opened https://silent-signals-frontend.onrender.com in a real browser and observed manually that the page loaded, "Use sample location" populated 52.52, 13.41, and submitting returned current conditions, recommendations and the 24-hour forecast. No screenshot or console/network capture was recorded, so browser-enforced CORS is evidenced by the successful result rather than by a captured console. **The human manual real-browser check of the current site (`d246fa7`) is still open (task 12.1); automated headless Chrome runs are described below.**

Re-verification on 2026-12-13 (first at `f9d56c1`, repeated at `d246fa7` with the same results): `scripts/verify_deployment.py` gave 5 PASS (exit 0); the CORS preflight for the frontend origin returned 200; `/report` returned 200 with 24 hourly rows for Mumbai, Delhi and Berlin; `latitude=95` returned 422 `invalid_coordinates`; the Open-Meteo geocoding endpoint was reachable; a DOM dump of the production page shows the new markup. That header-level check did not cover a populated report, city search, geolocation or rendering. The automated browser runs (below) cover them.

First production end-to-end run on 2026-12-13 (HEAD `f9d56c1`, docs commit `1486c97`; `1486c97` is docs only): real headless Chrome driven through the DevTools Protocol against the production URLs. **39 of 41 checks passed.** Mumbai search, select (19.0728, 72.8826, "Mumbai, Maharashtra, India") and "Get report" rendered in 1.9 s (AQI 83 Moderate, 28.3 °C, UV 2.4; best hour 16:00 AQI 83; worst hour 00:00 AQI 130; 24 chart points; 24 table rows; freshness lines present; values matched a direct `/report` call). Delhi gave AQI 154. "zzzzqqqq" showed "No matching cities found.", a single character sent no request, and latitude 95 showed the validation message with no `/report` request. "Use my location" worked when granted (19.0760, 72.8777, "My location") and showed a message when denied, with manual entry still working. Escape closed the suggestions. There was no horizontal overflow at 1440 px or 390 px, no overlap and no uncaught exceptions. Two failures: the favicon returned 404, and the landing content stayed hidden after a validation error. Both were fixed in `d246fa7`, deployed, and verified on production by the re-run below.

Production end-to-end re-run on 2026-12-13 against `d246fa7`: same script plus a favicon check, **42 of 42 checks passed**. Mumbai (AQI 83 Moderate, 28.3 ?C, UV 2.4, values equal to a direct `/report` call), Delhi (AQI 154), no-results, single character, granted and denied geolocation and Escape all behaved as before. Latitude 95 showed "Latitude must be between -90 and 90." with no `/report` request and the landing visible again. The favicon loaded with no 404, there were no console messages, uncaught exceptions or failed requests, and no overflow at 1440 px (1440/1440) or 390 px (390/390). Screenshots are `e2e3-*.png` in `.tmp-shots` (uncommitted); only two were viewed (`e2e3-dashboard-1440-viewport.png`, `e2e3-landing-1440.png`).

| Category | Status | Evidence (2026-12-13) |
|---|---|---|
| (a) COMPLETED automated deployment checks | Done, all passed | Served-file SHA-256 match for five files at `d246fa7`, favicon 200 `image/svg+xml`, `verify_deployment.py` 5 PASS, CORS preflight 200, `/report` 200 for Mumbai, Delhi and Berlin, `latitude=95` 422, headless Chrome end-to-end 42/42 (including landing-after-error and favicon). |
| (b) REMAINING human review | NOT done | Task 12.1: a person opening the live site in a normal browser (city search, "Get report", "Use my location"). Visual review of the five screenshots not inspected. Safari, Firefox, real devices and an accessibility audit of the new palette were not done. |

The Render frontend deploy appears to need manual triggering, or a check of its auto-deploy setting: earlier deploys lagged, the cause is unconfirmed and there is no dashboard access in this record. Details are in [HANDOFF.md](HANDOFF.md#production-end-to-end-re-run-in-headless-chrome-2026-12-13-production-serving-d246fa7).

Limits of this verification: backend logs were not captured. The backend is on the free plan with cold starts. There is no authentication or rate limiting. The `Dockerfile` is unused and unbuilt, `pip-audit` was run once as a point-in-time check (0 known vulnerabilities, see [Dependency audit](#dependency-audit-pip-audit)), the adapted model is unevaluated, contextual AI is deferred, and phase-d tasks 12 and 13 are blocked. Production readiness is still not claimed.

What the phase added in the repository:

- **Static frontend** in `frontend/` (`index.html`, `styles.css`, `config.js`, `app.js`): plain HTML, CSS and JavaScript, no build step. It calls `GET /report` on the API base URL set in `frontend/config.js` (the production backend URL since `92ddd5d`) and renders the result with `textContent` only. Frontend tests are in `tests/test_frontend_static.py` and `tests/test_frontend_contract.py`.
- **CORS setting** `SILENT_SIGNALS_CORS_ORIGINS`: a comma-separated list of exact browser origins. When it is unset or blank, CORS is off and no CORS headers are sent. When it is set, `app/api.py` adds Starlette's `CORSMiddleware` with the configured origins, methods `GET` and `OPTIONS` only, and credentials not allowed. A wildcard (`*`), an entry without `http://` or `https://`, and an entry with a path, query or fragment are rejected. An invalid value stops the server at startup, like the other `SILENT_SIGNALS_*` settings. Changes were limited to `app/config.py` and the CORS wiring in `app/api.py`. Tests are in `tests/test_cors_config.py` and `tests/test_api_cors.py`.
- **Deployment configuration**: `render.yaml` (one web service and one static site, with `SILENT_SIGNALS_CORS_ORIGINS` set in the Render dashboard rather than stored in the repository), `.env.example`, and `scripts/verify_deployment.py` (a standard-library check script, tested against an injected fake fetcher). Tests: `tests/test_render_yaml.py`, `tests/test_verify_deployment.py`, `tests/test_repo_hygiene.py`.
- **Still no database.** The service has no database and stores nothing. Each `/report` request fetches fresh data from Open-Meteo. Recommendations remain rule-based.
- `Dockerfile` is unchanged. No Docker command was run in this phase.

Test results at the checkpoint after the configuration and security tasks (historical, Python 3.11.9):

| Command | Result |
| --- | --- |
| `python -m pytest` | 1314 passed, 9 skipped |
| `python -m pytest phase_d tests` | 2161 passed, 9 skipped |

Current counts, verified on `d246fa7` on 2026-12-13 (Windows, `SILENT_SIGNALS_*` unset; the full offline suite is 1601 passed, 9 skipped, and the hygiene and README sync tests are 19 passed; other counts in this section were measured at `f9d56c1`):

| Command | Result |
| --- | --- |
| `python -m pytest` | 1581 passed, 9 skipped |
| `python -m pytest` over the research test folder plus `tests` | 2428 passed, 9 skipped |
| `node --check frontend/app.js` | passes |

The same 9 skips occur in both runs: 7 need `RUN_LIVE_TESTS=1`, 1 needs AF_UNIX (not on Windows), 1 needs PyYAML (not installed). These runs made no request to Open-Meteo and did not set `RUN_LIVE_TESTS`. Known flake: see the separate review item `tests/conftest.py` below (NOT APPLIED). Run the tests with `SILENT_SIGNALS_*` unset. The dashboard logic tests need Node, and `.github/workflows/ci.yml` does not install it explicitly, so CI may or may not run them (not verified).

Done since the checkpoint above: the branch was pushed and merged (PR #9), the backend and frontend were deployed to Render, `SILENT_SIGNALS_CORS_ORIGINS` was set, and `scripts/verify_deployment.py` was run against production. See [HANDOFF.md](HANDOFF.md) for the evidence and the demo script.

Not done in this phase and still pending:

- A Docker build check and the phase D adapted-model evaluation. The dependency audit (`pip-audit`) was done; see [Dependency audit](#dependency-audit-pip-audit).

## Changes since the dashboard launch commit d689ae2

`d689ae2` (AaronJJacob2007) launched the first full dashboard (dark theme, city preset buttons, AQI hero and gauge, metric cards, 24-hour chart, activity guide, freshness line, retry). Later commits on `main`, all deployed:

| Commit | Author | Change |
| --- | --- | --- |
| `f8aae3f` | AaronJJacob2007 | Research files `phase_d/`, `adaption_pilot_training.jsonl` and `silent_signals_contextual_v1.jsonl` are now tracked on `main`. They are not part of the deployed app, and their evaluation is still blocked. |
| `ccbc0c7` | Aisley | `README.md` update (project overview and live deployment details). |
| `f9d56c1` | Aisley | "Botanical Editorial" redesign (ivory `#F5F3EA`, sage `#E5E9DF`, forest `#47634F`, deep forest `#263A30`), a landing page with a landing-to-dashboard transition, and dynamic city search. `tests/test_dashboard_static.py` was edited to allow exactly one external URL string in `app.js`. |

City search: the browser calls `https://geocoding-api.open-meteo.com/v1/search` directly (350 ms debounce, stale requests aborted, 10 s timeout). The typed query therefore goes to Open-Meteo's geocoding service, not through the backend. Selecting a result fills the coordinates, and the user then presses "Get report". The preset buttons are no longer shown, and the "Use sample location" button is hidden by CSS but kept in the markup for tests. The request timeout (75 s) and the 8 s cold-start notice are unchanged. Backend, `render.yaml`, `config.js` and the API contract did not change.

Contributors (from `git log`): AaronJJacob2007 and "Aaron Jacob" (apparently one person on two git identities, not verified) and Aisley.

## Summary

| Area | State |
| --- | --- |
| Offline test suite | 1601 passed, 9 skipped (`python -m pytest` on `main` at `d246fa7`, 2026-12-13). Historical: 731 passed, 8 skipped at `f3bda4b` |
| Python versions | 3.11.9 and 3.12.10 locally, 3.11 and 3.12 in CI. The Docker image uses Python 3.12.16 |
| CI (GitHub Actions) | `test (3.11)`, `test (3.12)` and `lowest-bounds` all pass on `main` (run #7, `f3bda4b`) |
| Live API tests | Opt-in. Written, never run |
| Docker image | Built and run once locally (2026-12-12). Its health, non-root user, safe endpoint checks and startup validation passed. Never pushed to a registry. `/report` with valid coordinates was not sent through it |
| Golden report | Covers only "Good" air-quality hours |
| Production readiness | Not claimed. See [Not verified](#not-verified) |

## Milestones

| Phase | Pull request | Merge commit | What it delivered |
| --- | --- | --- | --- |
| A | #1 `feat/recommendation-validation` | `83de26c` | Recommendation validation and hardening of the core pipeline, configuration, typed report models, HTTP-level integration tests, an opt-in live smoke test |
| B | #2 `feat/fastapi-api` | `bb1b823` | FastAPI application with `/health` and `/report`, API error models, API tests, README |
| C | #3 `feat/e2e-integration-readiness` | `bc34cc2` | Network guard for tests, consistent error responses, startup configuration check, real-endpoint flow tests, golden report and contract snapshot, live tests with failure classification, Dockerfile, CI workflow, README update |
| (docs) | #4 `docs/readme-verified-ci` | `d555361` | README updated to the verified CI state |
| (docs) | #5 `docs/project-status` | `f3bda4b` | This status document |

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

Pure Python 3.11/3.12 service, one external data source (Open-Meteo), no database, no authentication. A static frontend in `frontend/` was added in the deployment and finalization phase; it is a separate browser app that calls the API, not part of `app/`.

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

Five optional environment variables, with defaults: `SILENT_SIGNALS_AIR_QUALITY_URL`, `SILENT_SIGNALS_WEATHER_URL`, `SILENT_SIGNALS_TIMEOUT_SECONDS` (20), `SILENT_SIGNALS_FORECAST_DAYS` (1, allowed 1 to 7), and `SILENT_SIGNALS_CORS_ORIGINS` (empty, CORS off; added in the deployment and finalization phase). No `.env` file is read.

### Tests (`tests/`)

- At `f3bda4b`: 23 test files and four helper modules (`conftest.py`, `http_fakes.py`, `network_guard.py`, `live_support.py`).
- Pure unit tests, tests with the pipeline replaced, tests with only `requests.get` replaced (saved real responses in `tests/fixtures/`), golden and contract tests, network-guard tests, and opt-in live tests. The README has a table of what each file fakes.
- `pytest.ini` sets `pythonpath = .`, so both `pytest` and `python -m pytest` work, and registers the markers `live` and `expects_blocked_network`.

### Dependencies

- Runtime: `requests`, `pydantic`, `fastapi`, `uvicorn`, all with lower bounds only (`requirements.txt`).
- Development: `pytest`, `httpx`, `pandas` (`requirements-dev.txt`). `pandas` is used only by the dataset scripts.

## Verification

### Offline test suite

Run on `main` at `f3bda4b` (the code is identical to `d555361`; only this document was added), Python 3.11.9, `RUN_LIVE_TESTS` not set:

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
| #6 | PR #5 | `a1ba349` | pass | pass | pass |
| #7 | push to `main` | `f3bda4b` | pass | pass | pass |

The lowest-bounds failure was fixed in `56ae733` by pinning Pydantic 2.0.2 in `constraints-lowest.txt`. The lowest versions that pass are: requests 2.27.0, pydantic 2.0.2, fastapi 0.100.0, uvicorn 0.23.0, pytest 7.0.0, httpx 0.24.0.

### Docker image verification

Run once on 2026-12-12 on Windows with Docker Desktop (engine 29.9.2), from `main` at `f3bda4b`. Only safe requests were sent: no request with valid coordinates, and no contact with Open-Meteo. The image was removed afterwards, so the digests below identify that one build only. A rebuild can differ, because the base tag moves and `pip` resolves the newest dependency versions.

| Item | Result |
| --- | --- |
| Build | `docker build --progress=plain -t silent-signals:verify .` succeeded in about 65 seconds |
| Base image | `python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016`, Python 3.12.16 |
| Image | `silent-signals@sha256:a875659b21b45e8a96264a90401978cd1545a07f0673d2474d45bed7594e7754`, 206,248,256 bytes, linux/amd64 |
| Installed from `requirements.txt` | fastapi 0.168.0, starlette 1.10.0, pydantic 2.14.4, pydantic-core 2.50.5, requests 2.34.2, uvicorn 0.56.0, anyio 4.16.0 (newest at build time, not pinned) |
| Image configuration | User `appuser`, working directory `/srv`, the `CMD` of the Dockerfile (uvicorn serving `app.api:app` on 0.0.0.0, container port 8000), a health check on the local `/health` every 30 seconds, no `SILENT_SIGNALS_*` variable |
| Contents | `/srv` holds `app/` and `requirements.txt`, with no `tests/` or `data/`. It also held stale `__pycache__` files copied from the local working tree (see below) |
| Run | `docker run -d --name ss-verify -p 127.0.0.1:18000:8000 silent-signals:verify`, reachable on localhost only |
| Health | `healthy` with two passing checks and a failing streak of 0, still `healthy` about 70 seconds later, 0 restarts |
| Runtime user | `uid=999(appuser)`. PID 1 (uvicorn) also ran as uid 999 |
| Logs | Startup lines and the requests below only. 0 tracebacks, 0 ERROR and 0 WARNING lines |

Requests sent to `127.0.0.1:18000`:

| Request | Status | Body |
| --- | --- | --- |
| `GET /health` | 200 | `{"status":"ok"}` |
| `GET /report?latitude=95&longitude=0` | 422 | `invalid_coordinates` |
| `GET /report?latitude=abc&longitude=0` | 422 | `invalid_request` |
| `GET /nope` | 404 | `not_found` |
| `POST /health` | 405 | `method_not_allowed`, with `Allow: GET` |

Startup validation inside the container: `docker run --rm --network none -e SILENT_SIGNALS_TIMEOUT_SECONDS=abc silent-signals:verify` exited with code 3. The log shows `ConfigurationError: SILENT_SIGNALS_TIMEOUT_SECONDS must be a number greater than 0, got 'abc'` and `Application startup failed. Exiting.`

Cleanup: only the verification container and the `silent-signals:verify` image were removed. The base image layers, the build cache and the unrelated containers and images on the machine were not touched.

Finding: `.dockerignore` listed `__pycache__` and `*.pyc` without `**/`, so they matched only at the context root and the nested `app/__pycache__` of the local working tree was copied into the image. A clean checkout, such as CI, has no such folder. A fix (`**/__pycache__` and `**/*.pyc`) was checked separately: in a test context with caches at three depths and a stray `.pyc`, the old patterns copied 7 entries into the image and the new patterns copied none, while real sources were still included. Pull request #6 (merge commit `319c451`) merged this `.dockerignore` correction into `main`. The image check above was done before the fix.

### Dependency audit (pip-audit)

Task 13.2 is done. `pip-audit` was run on 2026-12-13 (local clock, India Standard Time, about 08:28 to 08:31) in a throwaway virtual environment outside the repository (`C:\RIU\.venv-audit`). No dependency, application code, `render.yaml`, configuration or test file was changed, because no vulnerability was reported and none was needed.

| Run | Input | Packages audited | Known vulnerabilities |
|---|---|---|---|
| A | `requirements.txt` (runtime) | 18 | 0 |
| B | `requirements-dev.txt` | 29 | 0 |
| C | pip freeze of the local test venv, with `--no-deps --disable-pip` | 30 | 0 |

- Tool: `pip-audit` 2.10.1. The audit environment used Python 3.11.9. Production (`render.yaml`, `PYTHON_VERSION`) uses Python 3.12.10, so the audited sets are not the production environment.
- The date comes from file timestamps of the run outputs, the `pip-audit` install time (08:23 the same day) and the system clock, which agree.

Scope and limits:

- Only the versions that resolved or were installed at the time of the run were audited. `requirements.txt` has lower bounds only, so Render resolves its own set at deploy time, which may differ from runs A and B.
- The result reflects the state of the vulnerability database at that time.
- `constraints-lowest.txt` (the lowest-bounds CI check) was not audited.
- The freeze in run C is not hash-pinned. `pip-audit` warned about this for `--no-deps`.
- This is a point-in-time result and not a guarantee that the dependencies are free of vulnerabilities.
- `.github/workflows/ci.yml` has no audit step, so nothing re-runs the audit automatically.
### Repository state

At the time of the Phase A to C snapshot, `main` was `f3bda4b`, level with `origin/main`, with five merge commits (PR #1 to #5), and the branches of PRs #1 to #5 had been deleted on GitHub after merging (checked with git ls-remote). Since then `main` has advanced to `d246fa7` (see above).

## Not verified

- **Live API tests.** `tests/test_live_smoke.py` and `tests/test_live_api.py` are opt-in (`RUN_LIVE_TESTS=1`) and have never been executed. Their failure classification and request budget are tested offline only. Real Open-Meteo requests so far: one request per endpoint to capture the saved fixtures, and a few unplanned requests from an inspection script during Phase C. That script returned a complete real response for one coordinate pair, but it was not a test and is not counted as verification.
- **Docker image, beyond the one local check.** The image was built and run once on one machine (amd64, Docker Desktop on Windows), and the results are in [Docker image verification](#docker-image-verification). Not verified: `/report` with valid coordinates through the container, pushing or pulling the image from a registry, running it under an orchestrator, TLS, load testing, authentication, other CPU architectures, and a build with Python 3.11 (`--build-arg PYTHON_VERSION=3.11`).
- **Production readiness.** This project is not declared ready for production use. Registry deployment, TLS, load testing and authentication have not been done, and no caching or rate limiting exists.
- **A running server against the real API.** The server was started once on localhost for requests that make no upstream call (`/health`, `/docs`, `/openapi.json`, invalid coordinates). `/report` with valid coordinates through a running server has not been checked.
- **Python versions other than 3.11 and 3.12.**
- **Operating systems other than Windows (local) and Ubuntu (CI).**

## Outstanding limitations

Product and operations:

- Separate review item, NOT APPLIED: `tests/conftest.py` `clean_settings_environment` clears only four variables, not `SILENT_SIGNALS_CORS_ORIGINS`. Reproduced: 8 failures in `tests/test_config.py` with the variable set, 32 passes without it. Proposed one-line change: add `SILENT_SIGNALS_CORS_ORIGINS` to `SETTING_VARIABLES`. Status: awaiting owner review and approval; `tests/conftest.py` and all tests are untouched. Workaround: run the tests with `SILENT_SIGNALS_*` unset.
- The landing-after-error and favicon fixes (`d246fa7`) are deployed and verified on production by automated checks. The human real-browser review (task 12.1) is still open.
- No authentication, no caching, no rate limiting. CORS is off by default and is enabled only through `SILENT_SIGNALS_CORS_ORIGINS` (see [Deployment and finalization phase](#deployment-and-finalization-phase)). Each `/report` request makes two Open-Meteo requests.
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
- Dependency bounds are lower bounds only. There is no lock file, so a Docker build resolves the newest versions at that time.
- Resolved: `main` now excludes nested `__pycache__` directories and `.pyc` files from the Docker build context with the recursive patterns `**/__pycache__` and `**/*.pyc` (PR #6, `319c451`).
- Two commit messages on `main` (`8f79239`, `6132eef`) start with an invisible byte-order mark. Removing it would need a history rewrite of `main` and is not planned.
- There is no `.gitattributes`. With `core.autocrlf=true` on the development machine, some working files use CRLF locally while the committed files use LF.

## Reproducing the verification

From the repository root, with `pip install -r requirements-dev.txt`:

```
python -m pytest -rs
```

Result at `d246fa7` on Windows: 1601 passed, 9 skipped (731 passed, 8 skipped at `f3bda4b`; the AF_UNIX test runs on platforms that support it). To run the live tests, which make at most four real Open-Meteo requests, see the Live tests section of the README.