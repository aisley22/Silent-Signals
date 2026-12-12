"""Live smoke test against the real Open-Meteo API.

This test is opt-in. It is skipped unless RUN_LIVE_TESTS=1 is set (the skip
is done by the hook in tests/conftest.py). To run it:

    RUN_LIVE_TESTS=1 pytest -m live

PowerShell:

    $env:RUN_LIVE_TESTS=1; pytest -m live

Budget: this test makes 2 upstream calls (weather and air quality) and
test_live_api makes 2, so a full live run makes 4 (LIVE_BUDGET). Failures are
labelled "INFRASTRUCTURE FAILURE" (skipped: rate limit, 5xx, network down) or
"APPLICATION FAILURE" (failed: our code or the upstream contract is wrong).
"""

import pytest

from app import data_fetcher
from app.errors import AllSourcesUnavailableError
from app.models import EnvironmentReport
from app.pipeline import get_environment_report
from live_support import RecordingGet, apply_verdict, classify_run


@pytest.mark.live
def test_live_report_for_sample_location():
    recorder = RecordingGet()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(data_fetcher.requests, "get", recorder)
        try:
            report = get_environment_report(52.52, 13.41)
        except AllSourcesUnavailableError:
            apply_verdict(classify_run(recorder.calls))
            raise
    apply_verdict(classify_run(recorder.calls, api_status=200))

    assert set(report.keys()) == {
        "latitude",
        "longitude",
        "current",
        "hourly",
        "warnings",
    }
    assert len(report["hourly"]) > 0
    assert isinstance(report["warnings"], list)
    EnvironmentReport.model_validate(report)
