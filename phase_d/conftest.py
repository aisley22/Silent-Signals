"""Pytest setup for the Phase D tests (applies to phase_d/ only)."""

import pytest
from tests.network_guard import check_no_blocked_attempts, install_guard

try:
    import numpy  # noqa: F401

    _NUMPY_MISSING = False
except ImportError:
    _NUMPY_MISSING = True

_PHASE_D_DIR = __file__.rsplit("conftest.py", 1)[0]


def pytest_collection_modifyitems(config, items):
    """Skip every Phase D test when NumPy is not installed."""
    if not _NUMPY_MISSING:
        return
    skip = pytest.mark.skip(
        reason="numpy (listed in phase_d/requirements-phase-d.txt) is not installed"
    )
    for item in items:
        if str(item.path).startswith(_PHASE_D_DIR):
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def block_external_network(request, monkeypatch):
    """Block every non-loopback connection, as tests/conftest.py does.

    A blocked attempt fails the test at teardown unless the test is marked
    "expects_blocked_network".
    """
    attempts = install_guard(monkeypatch)
    yield
    if request.node.get_closest_marker("expects_blocked_network"):
        attempts.clear()
    check_no_blocked_attempts(attempts)
