# Silent Signals: Handoff Report (deployment-and-finalization)

Branch `feat/deployment-and-finalization` was pushed and merged to `main` (PR #9, merge commit `5fb03f3`). The frontend `config.js` update (`92ddd5d`) is also on `main`.

## Deployment status

**Deployed to production on Render and verified at header level on 2026-12-13.**

| Item | Value |
|---|---|
| Backend_URL | https://silent-signals-api-hlze.onrender.com |
| Frontend_URL | https://silent-signals-frontend.onrender.com |
| `SILENT_SIGNALS_CORS_ORIGINS` | Set to the Frontend_URL by the Operator in the Render dashboard (not stored in the repository) |
| Deployed commit | Includes `92ddd5d` |
| Database | None (not applicable) |

Details are in [Deployment evidence](#deployment-evidence). The limits of that evidence are listed there too. A real-browser check was observed manually by the operator; no screenshot or console/network capture was recorded.

## Deployment evidence

Observed on 2026-12-13 against the production URLs above. No secret is involved.

- `config.js` served by the live frontend contains the backend URL. The frontend root returns 200 and contains `Silent Signals`.
- `scripts/verify_deployment.py --backend-url https://silent-signals-api-hlze.onrender.com --frontend-url https://silent-signals-frontend.onrender.com`: **5 PASS, exit 0**:
  - `/health`: 200 `{'status': 'ok'}`
  - `/report`: 200 with keys `latitude`, `longitude`, `current`, `hourly`, `warnings`
  - frontend root: 200, contains `Silent Signals`
  - CORS: `Access-Control-Allow-Origin` echoes the frontend origin
  - CORS: no `Access-Control-Allow-Origin` for `https://example.invalid`
- CORS preflight `OPTIONS /report` with the frontend origin: 200, allow-origin echoed, allow-methods `GET, OPTIONS`, no `Access-Control-Allow-Credentials`. With a disallowed origin: 400 and no allow-origin.
- `GET /report?latitude=52.52&longitude=13.41`: 200, 24 hourly entries, 0 warnings, about 1.6 s.
- Error handling: latitude 95 gives 422 `invalid_coordinates`; non-numeric input gives 422 `invalid_request`; missing parameters give 422; an unknown path gives 404 with the `not_found` envelope. No stack traces or file paths appeared in any body.
- Real-browser check (observed manually by the operator, not captured): On 2026-12-13 the operator opened https://silent-signals-frontend.onrender.com in a real browser and observed manually that the page loaded, "Use sample location" populated 52.52, 13.41, and submitting returned current conditions, recommendations and the 24-hour forecast. No screenshot or console/network capture was recorded, so browser-enforced CORS is evidenced by the successful result rather than by a captured console.
- Backend log lines were not captured for this record.

### Limitations of this evidence

- The real-browser check was manual and not recorded: no screenshot and no console or network capture exist. Backend logs were not captured either.
- The backend is on the free plan, so cold starts apply (the first request after inactivity can take about a minute). The local, undeployed frontend waits up to 75 s; the deployed one still waits 30 s.
- No authentication and no rate limiting.
- The `Dockerfile` is unused for this deployment and was not built in this phase.
- `pip-audit` was run once as a point-in-time check (see [Dependency audit](#dependency-audit-pip-audit)); it is not repeated in CI.
- The adapted model is unevaluated and contextual AI is deferred. Recommendations remain rules-based.
- phase-d tasks 12 and 13 are BLOCKED. No research result exists.

## Frontend dashboard polish (local, NOT deployed)

**All changes in this section are LOCAL and uncommitted. Nothing was pushed or deployed.** The production frontend at the Frontend_URL still serves the earlier, plain page. Everything below describes the working tree only.

### What changed

Only files under `frontend/` and new test files were touched, plus this file. The backend (`app/`), `frontend/config.js`, `render.yaml`, requirements files, `README.md`, CORS and the API contract are unchanged. `README.md` was not changed. `DEPLOYMENT.md` had exactly one sentence corrected: the frontend report-request wait is now 75 s (a build deployed before the dashboard update still waits 30 s until it is redeployed; remove that parenthetical clause after redeploy).

- `frontend/index.html`, `frontend/styles.css`, `frontend/app.js`: rewritten as a dark, responsive dashboard.
- New tests: `tests/dashboard_harness.js`, `tests/test_dashboard_static.py`, `tests/test_dashboard_pure.py`, `tests/test_dashboard_logic.py`, `tests/test_dashboard_chart_focus.py`.
- Existing tests were not modified.

The page shows: a header with the selected location and last-updated line; city presets, "Use sample location", "Use my location" and manual coordinates; an AQI hero with a circular gauge and the API recommendations; temperature and UV index cards; a 24-hour AQI line chart with best and worst hour; an Outdoor Activity Guide; the existing hourly table; a status region with a Retry button; and a footer disclaimer.

### Architecture

Plain static HTML, CSS and JavaScript. There is no build step, no bundler, no package manifest, no linter and no formatter, and none was added. `config.js` and `app.js` are classic scripts loaded in that order. No external URL, font, CDN or library is used, and the only network call is `GET /report` on the backend.

Key parts of `frontend/app.js`:

- Pure functions (exported for tests): `categoryInfo`, `gaugeFraction`, `temperatureIndicator`, `uvIndicator`, `hourLabel`, `findBestWorstHours`, `chartGeometry`, `suggestTiming`, `formatBrowserTime`, `geolocationMessage`, `validateCoordinates`, `buildReportUrl`, and `fetchReport` (with an injectable `fetch` and timeout).
- DOM builders (text goes in with `textContent`; `innerHTML` is never used; SVG uses `createElementNS`): `renderHero`, `renderGauge`, `renderMetrics`, `renderChartSection`, `renderGuide`, `renderReport`, `renderError`.
- `initApp(doc, options)` wires presets, geolocation, submit and retry. `options` lets tests inject `fetchImpl`, timers, the clock and timeouts.
- `PRESET_CITIES` holds the preset coordinates.

### How to run locally

1. `python -m http.server 5500 --directory frontend` (from `Silent-Signals`).
2. IMPORTANT: `frontend/config.js` targets the production backend. That backend's CORS allows only `https://silent-signals-frontend.onrender.com`, so a page on `http://localhost:5500` cannot call it. For a local run, start a local backend with `SILENT_SIGNALS_CORS_ORIGINS=http://localhost:5500` (for example `python -m uvicorn app.api:app --port 8000`) and temporarily point `API_BASE_URL` in `config.js` at `http://localhost:8000`. Revert that edit before committing.
3. Open `http://localhost:5500`.

Without step 2 the page loads but every report request fails with a network error.

### Tests

Final counts verified in task 11.1 on 2026-12-13, Python 3.11.9:

| Command | Result |
|---|---|
| `python -m pytest` | 1581 passed, 9 skipped |
| `python -m pytest` over the research test folder plus `tests` (same command as in the earlier table below) | 2428 passed, 9 skipped |
| `node --check` on `app.js`, `config.js`, `tests/dashboard_harness.js` | passes |

- No build or lint step exists, so none was run.
- The skips are the same 9 in both runs: 6 live-API tests need `RUN_LIVE_TESTS=1`, 1 live smoke test needs the same, 1 test needs AF_UNIX (not on Windows), and 1 needs PyYAML (missing). The research test folder adds 847 tests with no skips.
- Intermittent failure seen on the first runs: `tests/test_config.py` reported `cors_origins ('http://localhost:5500',) != ()`. Confirmed cause: the `clean_settings_environment` fixture in `tests/conftest.py` clears only four variables and not `SILENT_SIGNALS_CORS_ORIGINS`, so an ambient value makes `tests/test_config.py::test_empty_means_default` fail (8 failures reproduced in a child process with the variable set; 32 passed without it). The variable lingered in a persistent shell after the local-rehearsal steps. There is no test or app defect, and no test was modified. Recommended separate change (needs approval): add the variable to `SETTING_VARIABLES` in `tests/conftest.py`. Until then, run the tests with `SILENT_SIGNALS_*` unset.

### Demo locations

| Name | Latitude | Longitude |
|---|---|---|
| Delhi | 28.6139 | 77.2090 |
| Mumbai | 19.0760 | 72.8777 |
| Bengaluru | 12.9716 | 77.5946 |
| Berlin | 52.5200 | 13.4050 |
| Sample location | 52.52 | 13.41 |

"Custom location" is used after manual edits. "Use my location" asks the browser for the position (one request, 10 s timeout, nothing stored or sent except the coordinates the user then submits).

### Existing backend dependency

The page depends on the existing `GET /report` endpoint and its response shape. Nothing in the backend was changed for this work.

### Behaviours and decisions

- Request timeout is 75 s (was 30 s). After 8 s without a response the page shows a "backend may be waking up" notice. This covers a Render free-plan cold start.
- Retry is kind-based: the Retry button appears only for network, timeout and unavailable failures, sends one request per click, and there is no automatic retry or polling.
- Guide action: the headline is a fixed text per AQI category. The first API recommendation is shown as the reason. Remaining recommendations are listed unchanged.
- Timing suggestion appears only when a later hour has a strictly lower AQI than the current one.
- Best and worst hour: on ties the first hour wins.
- Freshness: the page shows the Open-Meteo local reading time exactly as returned (no timezone conversion) and the browser time when the response arrived. Old data is cleared on a new request and on failure, so no stale report stays visible.

### Verification actually done

Headless Chrome screenshots at 1440, 768 and 375 px width against a LOCAL backend, run from a temporary copy of the frontend. Cases: success, error with retry, and invalid coordinate. Screenshots are kept in `C:\RIU\.tmp-shots` (outside the repository). Defects found in that review and fixed: icon rendering, table header wrapping, gauge centring, and a missing scroll hint on the chart. The chart scroll container is now keyboard-focusable (`tabindex` 0, `role` region, `aria-label` "AQI chart, scrollable", 3 px focus ring). This was verified by a headless Chrome screenshot at 375 px with page `scrollWidth` equal to `clientWidth` (no page-level horizontal overflow).

### NOT verified

- Production rendering of the new UI (it is not deployed).
- Gauge animation, and hover, focus and keyboard behaviour in a real browser.
- The reduced-motion setting.
- The cold-start notice and the geolocation prompt in a real browser.
- Edge, Safari and real devices.

### Known limitations

- No humidity, wind or pollen data: the API does not provide them.
- The chart scrolls horizontally on narrow screens.
- The chart shows AQI only; temperature and UV by hour are in the table.
- AQI categories are US-style.
- Recommendations are rules-based (AQI, temperature, UV). No AI is used. The adapted model is unevaluated and contextual AI remains deferred.
- `DEPLOYMENT.md` now says the frontend waits 75 seconds, but a build deployed before the dashboard update still waits 30 s until it is redeployed.
- The dashboard logic tests skip if Node is absent. `.github/workflows/ci.yml` does not install Node explicitly (ubuntu-latest runners normally include it; not verified), so CI may or may not run them.

### Three-minute demo script

| Time | Beat |
|---|---|
| 0:00 | Open the page. Point out the wake-up warning if the backend is cold. Open the backend `/health` URL 2 to 3 minutes before so it is warm. |
| 0:20 | Show the four presets and the sample location. |
| 0:35 | Select Delhi and submit. |
| 0:55 | Hero and gauge: AQI, category, headline, recommendations. |
| 1:15 | Temperature and UV cards. |
| 1:35 | 24-hour chart: hover or focus a point, then best and worst hour. |
| 2:05 | Outdoor Activity Guide, then the footer disclaimer. |
| 2:25 | Error case: enter latitude 95 and submit; show the clear message. |
| 2:40 | State plainly: recommendations are rules-based, AI is deferred, and the adapted model is unevaluated. |
| 3:00 | End. |

### Fallback if the Render backend is cold or unavailable

1. Open the backend `/health` URL 2 to 3 minutes before the demo to wake it.
2. If the page shows the waking-up notice, wait, then press Retry once.
3. If it is still down, show the screenshots in `C:\RIU\.tmp-shots`, or run the local rehearsal (local backend as above).
4. Do not claim live data when showing screenshots or a local run.

### BLOCKED items for this work (Operator)

- Final manual check in a real browser at phone, tablet and desktop widths.
- Approval to commit (branch and file list).
- Approval to push and deploy the static site.

## Premise corrections

- No frontend existed before this phase. A static frontend (`frontend/`) was added in this phase.
- The project has no database. None was added.
- Recommendations are produced by fixed rules from AQI, temperature and UV index.
- Contextual AI integration is deferred. The adapted model is unevaluated.
- phase-d tasks 12 and 13 are BLOCKED. No research metric is reported as a result.
- The project has no secrets. All deployment variables are configuration, not credentials.
- The API has no authentication and no rate limiting. Any caller can request any coordinates. The CORS restriction protects browsers only. It does not protect the API from direct callers.

## Test results (earlier deployment phase, task 11.1, 2026-12-13, Python 3.11.9)

These counts are from before the dashboard polish. Current counts are under [Frontend dashboard polish](#frontend-dashboard-polish-local-not-deployed).

| Command | Result |
|---|---|
| `pytest` | 1321 passed, 9 skipped |
| `python -m pytest` | 1321 passed, 9 skipped |
| `python -m pytest phase_d tests` | 2168 passed, 9 skipped |

- The earlier baseline for `phase_d tests` was 1,578 passed, 8 skipped. The count became 2168 passed after the new tests in this phase were added.
- The 9th skip is a `render.yaml` parity test, skipped because PyYAML is not installed.
- No `RUN_LIVE_TESTS=1` run was made and no automated test calls Open-Meteo.
- Limitation (task 4.7): frontend logic tests run in `tests/test_frontend_logic.py` with `tests/frontend_logic_harness.js`. See those files for how `app.js` functions are exercised.

## Local rehearsal (observed output)

Setup: backend `C:\RIU\.venv-ss\Scripts\python -m uvicorn app.api:app --port 8000` with `SILENT_SIGNALS_CORS_ORIGINS=http://localhost:5500`; static server `python -m http.server 5500 --directory frontend`. `frontend/config.js` was not edited (still `const API_BASE_URL = "";`). No browser was available, so the page was not loaded in a browser and no browser console check was made. The `/report` calls reached the live Open-Meteo service. Both processes were stopped afterwards (ports 8000 and 5500 no longer respond).

`python scripts/verify_deployment.py --backend-url http://localhost:8000 --frontend-url http://localhost:5500` (exit status 0):

```
PASS backend /health: 200 {'status': 'ok'}
PASS backend /report: 200 with keys ['latitude', 'longitude', 'current', 'hourly', 'warnings']
PASS frontend root: 200 and contains 'Silent Signals'
PASS cors allowed origin: Access-Control-Allow-Origin echoes http://localhost:5500
PASS cors unmatched origin: no Access-Control-Allow-Origin for https://example.invalid
```

Manual checks (Python urllib, `Origin: http://localhost:5500`):

```
OPTIONS /report?latitude=52.52&longitude=13.41 (Access-Control-Request-Method: GET) -> 200
  access-control-allow-origin: http://localhost:5500
  access-control-allow-methods: GET, OPTIONS
  access-control-allow-credentials: (absent)
GET /report?latitude=52.52&longitude=13.41 -> 200
  access-control-allow-origin: http://localhost:5500
  keys: latitude, longitude, current, hourly, warnings
  current: {'time': '2026-12-13T02:00', 'aqi': 27.0, 'aqi_category': 'Good', 'temperature': -0.9, 'uv_index': 0.0,
            'recommendations': ['Air quality is good for outdoor activities.', 'Consider carrying an extra layer of clothing.']}
  hourly entries: 24, warnings: []
GET /report?latitude=95&longitude=13.41 -> 422
  access-control-allow-origin: http://localhost:5500
  body: {"error":{"code":"invalid_coordinates","message":"latitude must be a number between -90 and 90, got 95.0"}}
```

## Local demonstration script

1. Terminal A (in `Silent-Signals`): `$env:SILENT_SIGNALS_CORS_ORIGINS="http://localhost:5500"; python -m uvicorn app.api:app --port 8000`
2. Terminal B: `python -m http.server 5500 --directory frontend`
3. Production URLs are listed under Deployment status; this script is for local use (the dashboard polish section has the updated page walkthrough). To use the page in a browser, temporarily set `API_BASE_URL = "http://localhost:8000"` in `frontend/config.js` (revert before committing), then open `http://localhost:5500`, click "use sample location" (52.52, 13.41) and submit. (For production, the operator observed the same steps manually on 2026-12-13; see Deployment evidence.)
4. Error case: `GET http://localhost:8000/report?latitude=95&longitude=13.41` returns 422 with `invalid_coordinates`.
5. Script check: `python scripts/verify_deployment.py --backend-url http://localhost:8000 --frontend-url http://localhost:5500`

## Files added and changed in the phase

Modified:
- `.gitignore`
- `PROJECT_STATUS.md`
- `README.md`
- `app/api.py` (CORS wiring only)
- `app/config.py` (`cors_origins` setting and parser)

Added (now committed and merged in PR #9):
- `.env.example`, `DEPLOYMENT.md`, `render.yaml`, `HANDOFF.md`
- `frontend/` (`index.html`, `styles.css`, `config.js`, `app.js`)
- `scripts/verify_deployment.py`
- `tests/frontend_logic_harness.js`
- `tests/test_api_cors.py`, `tests/test_cors_config.py`, `tests/test_error_response_hygiene.py`, `tests/test_frontend_contract.py`, `tests/test_frontend_logic.py`, `tests/test_frontend_static.py`, `tests/test_internal_error_hiding.py`, `tests/test_production_safety.py`, `tests/test_readme_rules_sync.py`, `tests/test_render_yaml.py`, `tests/test_repo_hygiene.py`, `tests/test_verify_deployment.py`

Untracked but NOT part of this phase and not to be staged: `adaption_pilot_training.jsonl`, `phase_d/`, `silent_signals_contextual_v1.jsonl`.

The `Dockerfile` is unchanged, is not used for this deployment, and has not been built (Docker daemon unavailable).

## Dependency audit (pip-audit)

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
## Outstanding Operator decisions

| Decision | Owner | Action required |
|---|---|---|
| Accept no database | Operator | Confirm the project stays database-free; persistence would need a new approved requirement. |
| Hosting plan | Operator | Currently Render `plan: free` (stops after inactivity, first request can take about a minute). Decide whether to move to a paid plan. |
| Frontend host | Operator | Decided in practice: Render static site (https://silent-signals-frontend.onrender.com). Vercel is not used. |
| Push and PR authorization | Operator | Done. The branch was pushed and PR #9 was merged to `main`. |
| Commit research files | Operator | Decide whether `adaption_pilot_training.jsonl`, `phase_d/`, `silent_signals_contextual_v1.jsonl` are committed. They are not staged now. |
| Run `pip-audit` | Operator | Done on 2026-12-13 (0 known vulnerabilities in three runs). Decide whether to add an audit step to CI; none exists. |

## BLOCKED items

| Task | Owner | Exact action required |
|---|---|---|
| Task | Status | Owner | Exact action required |
|---|---|---|---|
| 13.1 GitHub push and PR | Done (PR #9 merged) | n/a | None. |
| 13.2 `pip-audit` | Done (2026-12-13, 0 known vulnerabilities; see Dependency audit) | n/a | None. No dependency changes were made. |
| 13.3 Render deploy | Done | n/a | None. Backend_URL recorded above. |
| 13.4 Frontend deploy | Done (`92ddd5d`) | n/a | None. Frontend_URL recorded above. |
| 13.5 CORS variable | Done (set by the Operator) | n/a | None. |
| 13.6 Live verification | Done (header level and manual real-browser check by the operator) | n/a | None. No screenshot or console/network capture was recorded. |
| phase-d tasks 12 and 13 (13.7) | BLOCKED | Operator | Decide whether and when to run the adapted-model evaluation. No result exists. |
| Docker build check (13.8) | BLOCKED, not attempted | Operator | Make the Docker daemon available or approve a CI-based build check. |
