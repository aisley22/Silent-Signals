# Silent Signals: Handoff Report

Last updated against `main` at `f9d56c1` (equal to `origin/main`), 2026-12-13.

The deployment-and-finalization branch was merged to `main` as PR #9 (merge commit `5fb03f3`). The frontend `config.js` update (`92ddd5d`), the dashboard launch (`d689ae2`) and three later commits (listed under [Changes since the dashboard launch commit d689ae2](#changes-since-the-dashboard-launch-commit-d689ae2)) are also on `main`.

## Deployment status

**Production serves repository HEAD `f9d56c1`.** Checked on 2026-12-13 by fetching the production `index.html`, `app.js`, `styles.css` and `config.js` and comparing their hashes with the CRLF-normalized files at `f9d56c1`: all four match.

| Item | Value |
|---|---|
| Frontend_URL | https://silent-signals-frontend.onrender.com |
| Backend_URL | https://silent-signals-api-hlze.onrender.com (`/health` returned ok) |
| API docs | https://silent-signals-api-hlze.onrender.com/docs |
| `SILENT_SIGNALS_CORS_ORIGINS` | Set to the Frontend_URL by the Operator in the Render dashboard (not stored in the repository) |
| Deployed commit | `f9d56c1` |
| Database | None (not applicable) |

Details are in [Deployment evidence](#deployment-evidence), including what was NOT observed.

## Deployment evidence

No secret is involved in any item below.

### Re-verification of `f9d56c1` on 2026-12-13

Done by the orchestrator's verification step against the production URLs:

- Served `index.html`, `app.js`, `styles.css` and `config.js` match the files at `f9d56c1` (CRLF-normalized hashes).
- `scripts/verify_deployment.py` against production: **5 PASS, exit 0**.
- CORS preflight `OPTIONS /report` with the frontend origin: 200.
- `GET /report` returned 200 with 24 hourly rows for each of Mumbai, Delhi and Berlin.
- `latitude=95` returned 422 `invalid_coordinates`.
- The Open-Meteo geocoding endpoint (`https://geocoding-api.open-meteo.com/v1/search`) is reachable. The first result for "Mumbai" is 19.07283, 72.88261.
- A DOM dump of the production page shows the new markup (landing page, city search, "Use my location").

**Not observed by these automated checks:**

- A populated production report in a browser.
- City-search typing and selection on production.
- Geolocation ("Use my location").
- The visual rendering. Screenshots were created but nobody inspected them visually.
- Mobile on real devices.

**The operator's manual real-browser check of the NEW site (task 12.1 of the frontend-dashboard-polish spec) is still open, but it is now substantially covered by the automated browser run below.** The manual check described in "Earlier evidence" was done on the OLD site, before the redesign.

### Production end-to-end run in headless Chrome (2026-12-13, HEAD `f9d56c1`, docs commit `1486c97`)

Method: a script drove real headless Chrome through the DevTools Protocol against the production URLs. It is an automated run, not a human check. Result: **39 of 41 checks passed, 2 failed.**

Passed:

- Search "Mumbai", select the first result (19.0728, 72.8826, label "Mumbai, Maharashtra, India"), press "Get report": the report rendered in 1.9 s. AQI 83 (Moderate), 28.3 °C, UV 2.4. Best hour 16:00 (AQI 83), worst hour 00:00 (AQI 130). The chart had 24 points and the table 24 rows. The freshness lines were present. The values matched a direct `/report` call for the same coordinates.
- Switching to Delhi gave a new report (AQI 154).
- "zzzzqqqq" showed "No matching cities found." A single character sent no request.
- Latitude 95 showed the validation message and sent no `/report` request.
- "Use my location" with permission granted filled 19.0760, 72.8777 with the label "My location", and the report worked. With permission denied, the message was shown and manual entry still worked.
- Escape closed the suggestions.
- No horizontal overflow at 1440 px or 390 px, no overlapping key elements, no uncaught exceptions.

Failed (both found by this run):

1. `favicon.ico` returned 404 (the page had no icon).
2. The landing content stayed hidden after a validation error. The landing script hid it whenever `#results` had children without an `.empty` element, which also matched error messages.

Status of both: **fixed locally; verified locally in headless Chrome against a local backend; not yet deployed; verify after deploy.** The fix adds `frontend/favicon.svg` with a `<link rel="icon">` and a pure helper `shouldShowLanding` that hides the landing only while a report (a top-level `hero` section) is shown. Tests: `tests/test_dashboard_landing_favicon.py`. The local run showed the landing visible at start and after latitude 95, hidden after a Mumbai report, and visible again after a later validation error (the validation error replaces the report, so no stale report stays on screen). The favicon was served with 200 and there were no console errors.

Limits: this was automated headless Chrome, not a human. Seven screenshots were taken, and three of them were not inspected visually. Safari, Firefox and real devices were not tested. Task 12.1 (the human manual check) stays open.

### Earlier evidence (2026-12-13, before the dashboard and the redesign)

Observed against the same production URLs when the plain first frontend (`92ddd5d`) was deployed.

- `scripts/verify_deployment.py --backend-url https://silent-signals-api-hlze.onrender.com --frontend-url https://silent-signals-frontend.onrender.com`: **5 PASS, exit 0**:
  - `/health`: 200 `{'status': 'ok'}`
  - `/report`: 200 with keys `latitude`, `longitude`, `current`, `hourly`, `warnings`
  - frontend root: 200, contains `Silent Signals`
  - CORS: `Access-Control-Allow-Origin` echoes the frontend origin
  - CORS: no `Access-Control-Allow-Origin` for `https://example.invalid`
- CORS preflight `OPTIONS /report` with the frontend origin: 200, allow-origin echoed, allow-methods `GET, OPTIONS`, no `Access-Control-Allow-Credentials`. With a disallowed origin: 400 and no allow-origin.
- `GET /report?latitude=52.52&longitude=13.41`: 200, 24 hourly entries, 0 warnings, about 1.6 s.
- Error handling: latitude 95 gives 422 `invalid_coordinates`; non-numeric input gives 422 `invalid_request`; missing parameters give 422; an unknown path gives 404 with the `not_found` envelope. No stack traces or file paths appeared in any body.
- Real-browser check of the OLD site (observed manually by the operator, not captured): the operator opened the frontend in a real browser and observed that the page loaded, "Use sample location" populated 52.52, 13.41, and submitting returned current conditions, recommendations and the 24-hour forecast. No screenshot or console/network capture was recorded, so browser-enforced CORS is evidenced by the successful result rather than by a captured console.
- Backend log lines were not captured for this record.

### Limitations of this evidence

- The only real-browser check was manual, was done on the old site, and was not recorded. The new site has had no manual browser check yet. Backend logs were not captured.
- The backend is on the free plan, so cold starts apply (the first request after inactivity can take about a minute). The frontend waits up to 75 s and shows a "waking up" notice after 8 s.
- No authentication and no rate limiting.
- The `Dockerfile` is unused for this deployment and was not built in this phase.
- `pip-audit` was run once as a point-in-time check (see [Dependency audit](#dependency-audit-pip-audit)); it is not repeated in CI.
- The adapted model is unevaluated and contextual AI is deferred. Recommendations remain rules-based.
- phase-d tasks 12 and 13 are BLOCKED. No research result exists.

## Changes since the dashboard launch commit d689ae2

`d689ae2` (AaronJJacob2007) launched the first full dashboard (dark theme, city preset buttons). It is the last commit before the changes below.

| Commit | Author | Change |
|---|---|---|
| `f8aae3f` | AaronJJacob2007 | Research files `phase_d/` and two `.jsonl` files (`adaption_pilot_training.jsonl`, `silent_signals_contextual_v1.jsonl`) are now TRACKED on `main`. |
| `ccbc0c7` | Aisley | `README.md` update (project overview and live deployment details). |
| `f9d56c1` | Aisley | "Botanical Editorial" redesign and dynamic city search (see below). Also edited `tests/test_dashboard_static.py` so `app.js` may contain exactly one external URL string, the geocoding URL. |

What `f9d56c1` changed in the frontend (verified by reading `frontend/index.html`, `app.js` and `styles.css`):

- Theme: ivory `#F5F3EA` background, sage `#E5E9DF` surfaces, forest `#47634F` accent, deep forest `#263A30` text and header. It replaces the earlier dark theme.
- Landing page: an introduction, three feature cards (air quality, temperature and UV, activity planning) and a data-source line. When a report is shown, a small script hides the landing blocks. They return when the results area shows the placeholder, a loading message or an error again (fixed after `f9d56c1`, not yet deployed; see the end-to-end run above). A favicon (`frontend/favicon.svg`) was added in the same change.
- City search replaces the preset buttons. The browser itself calls `https://geocoding-api.open-meteo.com/v1/search` (6 results, English) after a 350 ms debounce, starting at 2 typed characters. A newer keystroke aborts the stale request, and a request that takes longer than 10 s is aborted with a "timed out" message. Selecting a result fills latitude and longitude and the selected-location label. The user then presses "Get report".
- The preset buttons are no longer shown. The `#city-presets` container is hidden and `PRESET_CITIES` still exists in `app.js`. The "Use sample location" button is hidden by CSS but kept in the markup so existing tests still work. The coordinate fields remain visible.
- The backend, `render.yaml`, `config.js` and the API contract did not change.

Not changed in `app.js` by the redesign (verified in the code): the 75 s request timeout (`REQUEST_TIMEOUT_MS`), the 8 s cold-start notice (`COLD_START_DELAY_MS`, message "Our environmental service is waking up. This may take around a minute. Please wait..."), the kind-based Retry button, and the rule that text is inserted with `textContent` (`innerHTML` does not appear in `app.js`).

## The dashboard as it is now

Plain static HTML, CSS and JavaScript: no build step, no bundler, no package manifest. `config.js` and `app.js` are classic scripts loaded in that order. `config.js` sets `API_BASE_URL` to the production backend.

The page shows (each item exists in the code at `f9d56c1`):

- A header with the brand, the selected location and a last-updated line.
- The landing introduction and feature cards described above (shown until a report is displayed).
- A location panel: "Search for a city", "Use my location" (browser geolocation), latitude and longitude fields, and a "Get report" button.
- A status area and a Retry button, which appears only for network, timeout and unavailable failures. One click sends one request. There is no automatic retry or polling.
- Once a report is loaded: an AQI hero with a circular gauge, category and the API recommendations; temperature and UV index cards; a 24-hour AQI line chart with best and worst hour; an Outdoor Activity Guide; the hourly table; warnings from the API if any; and a freshness line.
- A footer disclaimer: guidance is rule-based and not medical advice. Weather and air-quality data come from Open-Meteo.

Behaviours that remain from the dashboard launch:

- Guide action: the headline is a fixed text per AQI category. The first API recommendation is shown as the reason. Remaining recommendations are listed unchanged.
- A timing suggestion appears only when a later hour has a strictly lower AQI than the current one.
- Best and worst hour: on ties the first hour wins.
- Freshness: the Open-Meteo local reading time as returned (no timezone conversion) and the browser time when the response arrived. Old data is cleared on a new request and on failure.
- "Use my location" asks the browser for the position and then lets the user submit. The coordinates are sent to the backend only when the user submits.

### Data leaving the browser

- `GET /report` on the backend: the latitude and longitude.
- City search: the typed query text goes from the browser directly to Open-Meteo's geocoding service. It does not pass through the backend.
- Open-Meteo is the only data source (plus its geocoding service for city search).

### Key parts of `frontend/app.js`

- Pure functions (exported for tests): `categoryInfo`, `gaugeFraction`, `temperatureIndicator`, `uvIndicator`, `hourLabel`, `findBestWorstHours`, `chartGeometry`, `suggestTiming`, `formatBrowserTime`, `geolocationMessage`, `validateCoordinates`, `buildReportUrl`, and `fetchReport` (with an injectable `fetch` and timeout).
- DOM builders: `renderHero`, `renderGauge`, `renderMetrics`, `renderChartSection`, `renderGuide`, `renderHourly`, `renderWarnings`, `renderReport`, `renderError`. SVG is created with `createElementNS`.
- `initApp(doc, options)` wires the form, sample button, geolocation, submit and retry, and listens for the `city-selected` event. `options` lets tests inject `fetchImpl`, timers, the clock and timeouts.
- Two immediately-invoked blocks at the end of the file add the city search and the landing transition.
- Tests for the dashboard: `tests/dashboard_harness.js`, `tests/test_dashboard_static.py`, `tests/test_dashboard_pure.py`, `tests/test_dashboard_logic.py`, `tests/test_dashboard_chart_focus.py`.

### How to run locally

1. `python -m http.server 5500 --directory frontend` (from `Silent-Signals`).
2. `frontend/config.js` targets the production backend. That backend's CORS allows only `https://silent-signals-frontend.onrender.com`, so a page on `http://localhost:5500` cannot call it. For a local run, start a local backend with `SILENT_SIGNALS_CORS_ORIGINS=http://localhost:5500` (for example `python -m uvicorn app.api:app --port 8000`) and temporarily point `API_BASE_URL` in `config.js` at `http://localhost:8000`. Revert that edit before committing.
3. Open `http://localhost:5500`.

Without step 2 the page loads but every report request fails with a network error. City search does not need the backend.

## Tests

Verified on `f9d56c1` on 2026-12-13 (orchestrator verification step):

| Command | Result |
|---|---|
| `python -m pytest` | 1581 passed, 9 skipped |
| `python -m pytest` over the research test folder plus `tests` | 2428 passed, 9 skipped |
| `node --check` on `frontend/app.js` | passes |

- The same 9 skips occur in both runs: 7 need `RUN_LIVE_TESTS=1`, 1 needs AF_UNIX (not available on Windows), 1 needs PyYAML (not installed).
- Known flake: `tests/test_config.py::test_empty_means_default` (and related cases) fails if `SILENT_SIGNALS_CORS_ORIGINS` is set in the environment. The `clean_settings_environment` fixture in `tests/conftest.py` clears only four variables, not this one. There is no application defect. Recommended separate change (needs approval): add the variable to `SETTING_VARIABLES` in `tests/conftest.py`. Until then, run the tests with `SILENT_SIGNALS_*` unset.
- The dashboard logic tests skip if Node is absent. `.github/workflows/ci.yml` does not install Node explicitly (ubuntu-latest runners normally include it; not verified), so CI may or may not run them.
- No test calls Open-Meteo unless `RUN_LIVE_TESTS=1` is set. No such run was made.

### Known limitations

- Free-plan cold start: the first request after inactivity can take about a minute.
- No authentication and no rate limiting. The CORS restriction protects browsers only.
- AQI categories are US-style.
- The rules use AQI, temperature and UV only. No humidity, wind or pollen data.
- The chart shows AQI only and scrolls horizontally on narrow screens.
- The page has not been checked in Edge, Safari or on real devices, and reduced-motion, keyboard and geolocation behaviour has not been checked in a real browser on the new design.
- Recommendations are rules-based. No AI is used. The adapted model is unevaluated and contextual AI remains deferred.

## Contributors

`git log` shows commits under three author names. AaronJJacob2007 (30 commits) and "Aaron Jacob" (9 commits) appear to be the same person on different git identities (not verified). Their commits include the deployment configuration, the deployment evidence documents, the dashboard launch (`d689ae2`) and the research files (`f8aae3f`). Aisley has 3 commits: the README update (`ccbc0c7`), the Botanical Editorial redesign with city search (`f9d56c1`) and the repository's initial commit (`8531fd5`, 2026-12-11). PRs #8 and #9 were merged from branches under the `aisley22` GitHub account.

## Three-minute demo script

Before the demo: open `https://silent-signals-api-hlze.onrender.com/health` 2 to 3 minutes earlier so the free-plan backend is awake.

| Time | Beat |
|---|---|
| 0:00 | Open the frontend. Show the landing page and the three feature cards. |
| 0:20 | Type "Mumbai" in "Search for a city". Wait for the results, then select one. Point out that the typed text goes to Open-Meteo's geocoding service from the browser. |
| 0:45 | Press "Get report". If the waking-up notice appears, say that the free plan sleeps and wait. |
| 1:05 | Hero and gauge: AQI, category, headline, recommendations. |
| 1:25 | Temperature and UV cards. |
| 1:45 | 24-hour chart with best and worst hour, then the Outdoor Activity Guide. |
| 2:05 | Click "Use my location" (the browser asks permission). Say that coordinates are sent only when you submit. |
| 2:20 | Error case: type latitude 95 with any longitude and submit; show the clear message (the API answers 422 `invalid_coordinates`). |
| 2:40 | State plainly: recommendations are rules-based on AQI, temperature and UV. Contextual AI is deferred and the adapted model is unevaluated. |
| 3:00 | End. |

### Fallback if the Render backend is cold or unavailable

1. Open the backend `/health` URL 2 to 3 minutes before the demo to wake it.
2. If the page shows the waking-up notice, wait, then press Retry once.
3. If it is still down, run the local rehearsal (local backend, see [How to run locally](#how-to-run-locally)).
4. Do not present screenshots or a local run as live data. Say which one you are showing.

## Premise corrections

- No frontend existed before the deployment phase. A static frontend (`frontend/`) was added then.
- The project has no database. None was added.
- Recommendations are produced by fixed rules from AQI, temperature and UV index.
- Contextual AI integration is deferred. The adapted model is unevaluated.
- phase-d tasks 12 and 13 are BLOCKED. No research metric is reported as a result.
- The project has no secrets. All deployment variables are configuration, not credentials.
- The API has no authentication and no rate limiting. Any caller can request any coordinates. The CORS restriction protects browsers only. It does not protect the API from direct callers.

## Test results (earlier deployment phase, task 11.1, 2026-12-13, Python 3.11.9)

Historical counts from before the dashboard. Current counts are under [Tests](#tests).

| Command | Result |
|---|---|
| `pytest` | 1321 passed, 9 skipped |
| `python -m pytest` | 1321 passed, 9 skipped |
| `python -m pytest phase_d tests` | 2168 passed, 9 skipped |

- No `RUN_LIVE_TESTS=1` run was made and no automated test calls Open-Meteo.

## Local rehearsal (historical output)

Recorded during the deployment phase, before the dashboard. Setup: backend `uvicorn app.api:app --port 8000` with `SILENT_SIGNALS_CORS_ORIGINS=http://localhost:5500`; static server `python -m http.server 5500 --directory frontend`. No browser was available, so the page was not loaded in a browser. The `/report` calls reached the live Open-Meteo service. Both processes were stopped afterwards.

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
3. Temporarily set `API_BASE_URL = "http://localhost:8000"` in `frontend/config.js` (revert before committing), open `http://localhost:5500`, search for a city, select it and press "Get report". For the production page, see the [demo script](#three-minute-demo-script).
4. Error case: `GET http://localhost:8000/report?latitude=95&longitude=13.41` returns 422 with `invalid_coordinates`.
5. Script check: `python scripts/verify_deployment.py --backend-url http://localhost:8000 --frontend-url http://localhost:5500`

## Files added and changed

Deployment phase (PR #9, merged): modified `.gitignore`, `PROJECT_STATUS.md`, `README.md`, `app/api.py` (CORS wiring only), `app/config.py` (`cors_origins` setting and parser). Added `.env.example`, `DEPLOYMENT.md`, `render.yaml`, `HANDOFF.md`, `frontend/` (`index.html`, `styles.css`, `config.js`, `app.js`), `scripts/verify_deployment.py`, and the tests `tests/frontend_logic_harness.js`, `tests/test_api_cors.py`, `tests/test_cors_config.py`, `tests/test_error_response_hygiene.py`, `tests/test_frontend_contract.py`, `tests/test_frontend_logic.py`, `tests/test_frontend_static.py`, `tests/test_internal_error_hiding.py`, `tests/test_production_safety.py`, `tests/test_readme_rules_sync.py`, `tests/test_render_yaml.py`, `tests/test_repo_hygiene.py`, `tests/test_verify_deployment.py`.

Dashboard (`d689ae2`): rewrote `frontend/index.html`, `styles.css`, `app.js` and added the dashboard tests listed above. Later changes are in [Changes since the dashboard launch commit d689ae2](#changes-since-the-dashboard-launch-commit-d689ae2).

Research files `adaption_pilot_training.jsonl`, `phase_d/` and `silent_signals_contextual_v1.jsonl` are tracked on `main` since `f8aae3f`. They are not part of the deployed app, and `tests/test_repo_hygiene.py` checks that the deployment files do not reference them. Their evaluation is blocked (see below).

The `Dockerfile` is unchanged, is not used for this deployment, and has not been built (Docker daemon unavailable).

## Dependency audit (pip-audit)

Task 13.2 is done. `pip-audit` was run on 2026-12-13 (local clock, India Standard Time, about 08:28 to 08:31) in a throwaway virtual environment outside the repository. No dependency, application code, `render.yaml`, configuration or test file was changed, because no vulnerability was reported and none was needed.

| Run | Input | Packages audited | Known vulnerabilities |
|---|---|---|---|
| A | `requirements.txt` (runtime) | 18 | 0 |
| B | `requirements-dev.txt` | 29 | 0 |
| C | pip freeze of the local test venv, with `--no-deps --disable-pip` | 30 | 0 |

- Tool: `pip-audit` 2.10.1. The audit environment used Python 3.11.9. Production (`render.yaml`, `PYTHON_VERSION`) uses Python 3.12.10, so the audited sets are not the production environment.
- The requirements files, `constraints-lowest.txt`, `render.yaml` and the CI workflow are unchanged between `d689ae2` and `f9d56c1` (checked with `git diff`). The audit was not repeated after those commits.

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
| Manual browser check of the new site | Operator | Open (task 12.1), substantially covered by the automated headless Chrome run (39/41). A human should still check the landing page, city search, "Use my location", a populated report, the error case, and phone, tablet and desktop widths. |
| Deploy the landing and favicon fix | Operator | The fix is committed locally only. After push and deploy, verify on production: favicon loads (no 404), and the landing returns after a validation error (pending deploy verification). |
| `tests/conftest.py` fix | Operator | Approve adding `SILENT_SIGNALS_CORS_ORIGINS` to `SETTING_VARIABLES` (see [Tests](#tests)). |
| Audit in CI | Operator | `pip-audit` was run once (0 known vulnerabilities in three runs). Decide whether to add an audit step to CI; none exists. |

Done and no longer outstanding: push and PR authorization (PR #9 merged), committing the research files (tracked since `f8aae3f`), and the push and deploy of the dashboard and redesign (production serves `f9d56c1`).

## BLOCKED items

| Task | Status | Owner | Exact action required |
|---|---|---|---|
| 13.1 GitHub push and PR | Done (PR #9 merged) | n/a | None. |
| 13.2 `pip-audit` | Done (2026-12-13, 0 known vulnerabilities; see Dependency audit) | n/a | None. No dependency changes were made. |
| 13.3 Render deploy | Done | n/a | None. Backend_URL recorded above. |
| 13.4 Frontend deploy | Done (production serves `f9d56c1`) | n/a | None. Frontend_URL recorded above. |
| 13.5 CORS variable | Done (set by the Operator) | n/a | None. |
| 13.6 Live verification | Done at header level for `f9d56c1`; automated headless Chrome run done (39/41); manual real-browser check of the new site still open (task 12.1) | Operator | Run the manual check. After deploying the landing and favicon fix, repeat the two failed checks (pending deploy verification). |
| phase-d tasks 12 and 13 (13.7) | BLOCKED | Operator | Decide whether and when to run the adapted-model evaluation. No result exists. |
| Docker build check (13.8) | BLOCKED, not attempted | Operator | Make the Docker daemon available or approve a CI-based build check. |
