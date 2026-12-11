"""Shared pytest setup. pytest loads this file automatically."""

import os

import pytest

SETTING_VARIABLES = [
    "SILENT_SIGNALS_AIR_QUALITY_URL",
    "SILENT_SIGNALS_WEATHER_URL",
    "SILENT_SIGNALS_TIMEOUT_SECONDS",
    "SILENT_SIGNALS_FORECAST_DAYS",
]


@pytest.fixture(autouse=True)
def clean_settings_environment(monkeypatch):
    """Remove our settings variables before every test.

    "autouse" means every test gets this fixture without asking for it.
    This way a variable set on a developer's machine cannot change test
    results. Tests can still set variables with monkeypatch.setenv; they
    are undone automatically after each test.
    """
    for name in SETTING_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def pytest_collection_modifyitems(config, items):
    """Skip tests marked "live" unless RUN_LIVE_TESTS=1 is set.

    Live tests call the real Open-Meteo API, so they only run on request.
    """
    if os.environ.get("RUN_LIVE_TESTS") == "1":
        return
    skip_live = pytest.mark.skip(reason="set RUN_LIVE_TESTS=1 to run live tests")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)
