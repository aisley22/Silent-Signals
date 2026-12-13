# Silent Signals deployment runbook

**Status: deployed on Render. On 2026-12-13 production was verified to serve repository HEAD `d246fa7` (`d246fa7244b9ea9df1f280030d51ff9045effd16`): the served `index.html`, `app.js`, `styles.css`, `config.js` and `favicon.svg` match the CRLF-normalized files at that commit, and `favicon.svg` returns 200 `image/svg+xml`. `f9d56c1` was the previous deployed revision. Automated checks are complete (`verify_deployment.py` 5 PASS, CORS, `/report`, and a headless Chrome end-to-end run that passed 42 of 42 checks, including landing-after-error and the favicon). The human manual real-browser check of the new site (task 12.1) is still open.** Backend_URL: `https://silent-signals-api-hlze.onrender.com`. Frontend_URL: `https://silent-signals-frontend.onrender.com`. `SILENT_SIGNALS_CORS_ORIGINS` is set to the Frontend_URL in the Render dashboard (by the Operator; it is not stored in the repository). The Render frontend deploy appears to need manual triggering, or a check of its auto-deploy setting (earlier deploys lagged; cause unconfirmed). The evidence and its limits (including an earlier manual real-browser check of the old site by the operator, not captured) are in [HANDOFF.md](HANDOFF.md#deployment-evidence).

The rest of this document is the generic runbook. Every `<...>` placeholder below stands for a value you read from the hosting dashboard when you repeat the steps, for example in a new environment. Do not treat a deployment as successful until the connectivity check and browser check in [Verify the deployment](#verify-the-deployment) pass.

The repository ships these deployment files:

| File | Purpose |
| --- | --- |
| `render.yaml` | Render Blueprint: one Python web service (`silent-signals-api`) and one static site (`silent-signals-frontend`). |
| `.env.example` | Every backend variable with its default. Contains no secret. |
| `frontend/config.js` | Holds `API_BASE_URL`, the only frontend setting. |
| `scripts/verify_deployment.py` | Standard-library check of a running deployment. |

## No database

The project has no database. No database connection, migration or backup applies. Adding persistence requires a new approved requirement.

## Environment variables

The backend reads these variables (see `app/config.py`). None is a secret; all are configuration. Unset or blank means the default. An invalid value stops the server at startup.

| Name | Default | Required | Secret | Notes |
| --- | --- | --- | --- | --- |
| `SILENT_SIGNALS_AIR_QUALITY_URL` | `https://air-quality-api.open-meteo.com/v1/air-quality` | No | No | Must start with `http://` or `https://`. |
| `SILENT_SIGNALS_WEATHER_URL` | `https://api.open-meteo.com/v1/forecast` | No | No | Must start with `http://` or `https://`. |
| `SILENT_SIGNALS_TIMEOUT_SECONDS` | `20` | No | No | Number greater than 0. |
| `SILENT_SIGNALS_FORECAST_DAYS` | `1` | No | No | Whole number from 1 to 7. |
| `SILENT_SIGNALS_CORS_ORIGINS` | empty (CORS disabled) | Yes, for a separate frontend to work in a browser | No | Comma-separated origins such as `https://<frontend-host>`. No `*`, no path, query or fragment. A trailing `/` is removed. In `render.yaml` it is declared with `sync: false`, so you type the value in the Render dashboard and it is never stored in the repository. |
| `PORT` | none | Provided by Render | No | Render sets it. The start command uses `$PORT`. Do not set it yourself. |

`render.yaml` also sets `PYTHON_VERSION` to `3.12.10`. That is a Render build setting, not something the application reads.

## Deploy on Render

These steps are for the Operator. They were followed for the production deployment recorded above.

1. **Authorize.** In the Render dashboard, connect your GitHub account and allow Render to read the repository that contains this project. `render.yaml` must be at the root of that repository.
2. **Create the Blueprint.** In the dashboard choose New, then Blueprint. Select the repository and the branch you want to deploy. Render reads `render.yaml` and proposes two services. When prompted for `SILENT_SIGNALS_CORS_ORIGINS`, leave it blank for now (or enter a placeholder you will replace in step 7). Apply the Blueprint.
3. **Read the Backend_URL.** Wait for `silent-signals-api` to finish deploying. Its `https://<name>.onrender.com` address, shown at the top of the service page, is the Backend_URL.
4. **Edit `frontend/config.js`.** Change only this file. Set the value without a trailing path:

   ```js
   const API_BASE_URL = "https://<backend-host>";
   ```

5. **Commit and push** the change to the branch the Blueprint tracks. Render redeploys `silent-signals-frontend` from the push.
6. **Read the Frontend_URL.** Open the `silent-signals-frontend` service page and note its `https://<name>.onrender.com` address.
7. **Set `SILENT_SIGNALS_CORS_ORIGINS`.** In the `silent-signals-api` service, open Environment and set `SILENT_SIGNALS_CORS_ORIGINS` to the Frontend_URL, with no path. Save. Render restarts the service with the new value.

Then run [Verify the deployment](#verify-the-deployment).

### Free plan and cold starts

`render.yaml` uses `plan: free` for the backend. Free web services stop after about 15 minutes without inbound traffic, and the first request after a stop can take about a minute while the service starts ([Render docs: Your First Render Deploy](https://render.com/docs/your-first-deploy)). The frontend then shows its loading state, and the first `/report` request may be slow or time out in the browser (the frontend waits 75 seconds and shows a "waking up" notice after 8 seconds). Reload and retry once the service is awake.

**Outstanding Operator decision:** whether to keep the free plan or move the backend to a paid plan that does not stop. Change `plan` in `render.yaml` if you decide to move.

### Alternative: Vercel for the frontend

The frontend is plain static files, so Vercel can host it instead of the Render static site. The backend stays on Render.

1. Import the repository into Vercel as a new project.
2. Set the Root Directory to `frontend`, the Framework Preset to Other, and leave the build command and output directory empty.
3. Edit `frontend/config.js` as in the Render steps, commit and push.
4. Set `SILENT_SIGNALS_CORS_ORIGINS` on the Render backend to the Vercel URL (for example `https://<project>.vercel.app`).

No repository change is needed other than an optional `vercel.json`. If you use the Vercel frontend, you can remove the `silent-signals-frontend` entry from `render.yaml` so Render does not also create it. Vercel's dashboard options may differ from the above; check Vercel's current documentation.

### Dockerfile

The `Dockerfile` is unchanged, is not used for this deployment, and has not been built (the Docker daemon was unavailable). Render builds the backend with its native Python runtime.

## Local rehearsal

Run the backend and frontend on your machine first. From the repository root:

```powershell
$env:SILENT_SIGNALS_CORS_ORIGINS = "http://localhost:5500"
uvicorn app.api:app --port 8000
```

In a second terminal, serve the frontend on port 5500:

```powershell
python -m http.server 5500 --directory frontend
```

For the page to reach the local API, set `API_BASE_URL` in `frontend/config.js` to `"http://localhost:8000"` for the rehearsal, then open `http://localhost:5500` in a browser, select a city (city search needs internet access to Open-Meteo's geocoding service) or type coordinates, and submit. Restore `config.js` to the intended value before you commit. Production needs only that one file edited and committed.

## Verify the deployment

### Connectivity check

The connectivity check is one real `GET /report` call for the sample coordinates (latitude 52.52, longitude 13.41) that returns status 200. `/report` is the only endpoint that calls Open-Meteo. `GET /health` makes no upstream call, so an Open-Meteo outage does not make Render restart the backend.

Run the verification script from the repository root. It uses only the Python standard library and sends at most one request (`/report`) to the upstream service:

```powershell
python scripts/verify_deployment.py --backend-url https://<backend-host> --frontend-url https://<frontend-host>
```

Omit `--frontend-url` to skip the frontend and CORS checks (they print `SKIP`). It prints one `PASS`, `FAIL` or `SKIP` line per check and exits 0 only if no check failed. The checks are:

| Check | Passes when |
| --- | --- |
| `backend /health` | Status 200 and body `{"status": "ok"}`. |
| `backend /report` | Status 200 with keys `latitude`, `longitude`, `current`, `hourly`, `warnings`. A 502 or 504 prints "upstream unreachable", which points at Open-Meteo rather than the application. |
| `frontend root` | Status 200 and the page contains `Silent Signals`. |
| `cors allowed origin` | `Access-Control-Allow-Origin` equals the Frontend_URL origin. |
| `cors unmatched origin` | No `Access-Control-Allow-Origin` for `https://example.invalid`. |

The first request after a stop can take about a minute on the free plan (the script waits up to 60 seconds). Run the script again if the first run fails on timeout.

No automatic alerting is configured. The connectivity check is a manual check you run yourself. Render itself only watches `/health`.

Command run against production on 2026-12-13 (5 PASS, exit 0):

```powershell
python scripts/verify_deployment.py --backend-url https://silent-signals-api-hlze.onrender.com --frontend-url https://silent-signals-frontend.onrender.com
```

### Browser check

Open the Frontend_URL, search for a city (for example "Mumbai") and select a result, or type coordinates, press "Get report", and confirm the report renders and the browser developer tools console shows no CORS error. The city search calls `https://geocoding-api.open-meteo.com/v1/search` directly from the browser, so it needs no backend setting. Record the script output and this observation as deployment evidence, with no secret. On 2026-12-13 the operator did a manual check of the OLD site and observed a successful report, with no screenshot or console capture. The human manual check of the current site (`d246fa7`) is still open (see [HANDOFF.md](HANDOFF.md#deployment-evidence)). On 2026-12-13 a headless Chrome run confirmed on production that the favicon loads without a 404 and that the landing content returns after a validation error (latitude 95); that is an automated check, not a human one.

## Logs

In the Render dashboard open `silent-signals-api`, then Logs. Search for these lines, which indicate an upstream failure:

- `All data sources unavailable`: both Open-Meteo sources failed. The API answers 502 (`upstream_unavailable`) or 504 (`upstream_timeout`).
- `Upstream fetch error`: a fetch failure that the pipeline did not turn into a warning. The API answers 502.

`Report has warnings:` means one source failed but the other answered, so the report was still returned.

If the service fails to start because a `SILENT_SIGNALS_*` value is invalid, open the Logs from the failed deploy. The startup error names the variable and the rejected value, for example `SILENT_SIGNALS_FORECAST_DAYS must be a whole number from 1 to 7`. Fix the value in the dashboard Environment tab.

## Rollback

- **Backend.** In the Render dashboard open `silent-signals-api`, go to Events (or Deploys), find the previous successful deploy, and redeploy it (Rollback). Render's menu wording may differ slightly.
- **Frontend.** Revert the commit that changed `frontend/` (`git revert <commit>`), push, and let the static site redeploy. If you use Vercel, the push redeploys it the same way.

An environment variable change on Render takes effect through a restart. To undo one, restore the old value in the dashboard.

## Failure symptoms

| Symptom | Cause | Fix |
| --- | --- | --- |
| Health check fails after deploy | The service did not start: a bad `SILENT_SIGNALS_*` value, a failed build, or a start command error. | Read the deploy logs. Fix the named variable, or roll back the backend. |
| Browser shows a CORS error | `SILENT_SIGNALS_CORS_ORIGINS` is blank, or does not exactly match the Frontend_URL origin (scheme, host, port). | Set it to the Frontend_URL with no path, save, wait for the restart, and rerun the script's CORS checks. |
| Frontend shows "The service could not be reached" | `API_BASE_URL` is wrong or empty, the backend is stopped or still starting (cold start), or CORS blocks the call. | Check `frontend/config.js`, wait about a minute and retry, then check CORS. |
| `configuration_error` response (HTTP 500) | A `SILENT_SIGNALS_*` value became invalid at runtime. | Read the logs for `Configuration error`, then correct the variable. |
| `upstream_unavailable` (502) or `upstream_timeout` (504) | Open-Meteo is down or slow, or `SILENT_SIGNALS_TIMEOUT_SECONDS` is too low. | Retry later. Check the log lines above. Raise the timeout only if it is set too low. |
| First request is very slow | Cold start on the free plan after about 15 minutes idle. | Wait about a minute and retry. Move to a paid plan if this is unacceptable. |

## Not covered

This document does not add authentication or rate limiting. Any caller can request any coordinates, and the CORS setting restricts browsers only, not direct callers of the API.
