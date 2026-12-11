"""Live smoke test against the real Open-Meteo API.

This test is opt-in. It is skipped unless RUN_LIVE_TESTS=1 is set (the skip
is done by the hook in tests/conftest.py). To run it:

    RUN_LIVE_TESTS=1 pytest -m live

PowerShell:

    $env:RUN_LIVE_TESTS=1; pytest -m live
"""

import pytest

from app.models import EnvironmentReport
from app.pipeline import get_environment_report


@pytest.mark.live
def test_live_report_for_sample_location():
    report = get_environment_report(52.52, 13.41)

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
