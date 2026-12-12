# Test fixtures

Sanitized real Open-Meteo responses used by the HTTP-level integration tests.

- Capture date: 2026-12-12
- Sample Location: latitude 52.52, longitude 13.41
- Files:
  - `air_quality_response.json` from `air-quality-api.open-meteo.com/v1/air-quality`
  - `weather_response.json` from `api.open-meteo.com/v1/forecast`
- Request URL form: query parameters, with `hourly` sent as repeated keys (not comma-separated), e.g.
  `https://api.open-meteo.com/v1/forecast?latitude=52.52&longitude=13.41&hourly=temperature_2m&hourly=uv_index&forecast_days=1&timezone=auto`
- Sanitization: the files are real, unmodified responses, except that `generationtime_ms` is set to 0.5.
- The fixtures cover one calendar day (2026-12-11, offset +3600). Tests that need a current hour inject a fixed time derived from the fixture timestamps (`make_now`). Tests that use the real clock must not assert on `current` or `warnings`.
- Fixtures can be re-captured only with explicit approval.

## Golden report and contract snapshot

Two generated files guard against unintended changes. Both are checked by `tests/test_api_golden.py`.

- `report_golden.json`: the full `/report` response for 52.52, 13.41 built from the saved Open-Meteo responses with a fixed time. It protects the report content (hourly values, categories, recommendation texts, warnings).
- `contract_snapshot.json`: a summary of the API contract (paths, status codes, parameters, response model names, schema field names, and the list of error codes). It leaves out wording, titles and framework details, so a FastAPI upgrade alone does not fail the test.

Both files are generated from current behavior. Do not edit them by hand.

Regenerate them only after a deliberate change of the report content or the API contract (PowerShell):

```powershell
$env:UPDATE_SNAPSHOTS = "1"; pytest tests/test_api_golden.py; Remove-Item Env:UPDATE_SNAPSHOTS
```

Always review the `git diff` of both files before you commit them. Normal test runs never write these files; only `UPDATE_SNAPSHOTS=1` does.
