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
- The backend is on the free plan, so cold starts apply (the first request after inactivity can take about a minute).
- No authentication and no rate limiting.
- The `Dockerfile` is unused for this deployment and was not built in this phase.
- `pip-audit` was run once as a point-in-time check (see [Dependency audit](#dependency-audit-pip-audit)); it is not repeated in CI.
- The adapted model is unevaluated and contextual AI is deferred. Recommendations remain rules-based.
- phase-d tasks 12 and 13 are BLOCKED. No research result exists.

## Premise corrections

- No frontend existed before this phase. A static frontend (`frontend/`) was added in this phase.
- The project has no database. None was added.
- Recommendations are produced by fixed rules from AQI, temperature and UV index.
- Contextual AI integration is deferred. The adapted model is unevaluated.
- phase-d tasks 12 and 13 are BLOCKED. No research metric is reported as a result.
- The project has no secrets. All deployment variables are configuration, not credentials.
- The API has no authentication and no rate limiting. Any caller can request any coordinates. The CORS restriction protects browsers only. It does not protect the API from direct callers.

## Test results (task 11.1, 2026-12-13, Python 3.11.9)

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
3. Production URLs are listed under Deployment status; this script is for local use. To use the page in a browser, temporarily set `API_BASE_URL = "http://localhost:8000"` in `frontend/config.js` (revert before committing), then open `http://localhost:5500`, click "use sample location" (52.52, 13.41) and submit. (For production, the operator observed the same steps manually on 2026-12-13; see Deployment evidence.)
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
