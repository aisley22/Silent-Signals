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
- Tests derive `now` from the fixture timestamps and `utc_offset_seconds`, so the capture date does not matter.
- Fixtures can be re-captured only with explicit approval.
