"""Smoke tests for the Phase D test infrastructure."""

import socket

import pytest

np = pytest.importorskip("numpy")

from phase_d import phase_d_support as support  # noqa: E402
from tests.network_guard import NetworkBlockedError  # noqa: E402


def test_builders_deterministic_for_fixed_seed():
    a = support.build_observations(seed=7, missing_rate=0.1)
    b = support.build_observations(seed=7, missing_rate=0.1)
    c = support.build_observations(seed=8, missing_rate=0.1)
    assert a.keys() == b.keys()
    for key in a:
        assert np.array_equal(a[key], b[key], equal_nan=key not in ("location_id", "time"))
    assert not np.array_equal(a["us_aqi"], c["us_aqi"], equal_nan=True)
    assert support.build_csv(seed=7) == support.build_csv(seed=7)


def test_grid_locations_and_missing_values():
    data = support.build_observations(n_locations=3, n_hours=48, seed=1, missing_rate=0.2)
    assert len(np.unique(data["location_id"])) == 3
    first = data["time"][data["location_id"] == "loc_0"]
    assert np.all(np.diff(first) == np.timedelta64(1, "h"))
    assert np.isnan(data["pm2_5"]).any()
    assert not np.isnan(support.build_observations(seed=1)["pm2_5"]).any()


def test_csv_format_and_tiny_series():
    lines = support.build_csv(n_locations=2, n_hours=3, seed=0).splitlines()
    assert lines[0] == ",".join(support.CSV_COLUMNS)
    assert len(lines) == 1 + 2 * 3
    assert lines[1].split(",")[1] == "2024-01-01T00:00:00Z"
    tiny = support.tiny_series()
    assert tiny["us_aqi"].tolist() == [10, 20, 30, 40, 50, 60, 70, 80]


@pytest.mark.expects_blocked_network
def test_guard_blocks_non_loopback():
    # 192.0.2.1 is a reserved documentation address; the guard raises
    # before any packet is sent.
    with pytest.raises(NetworkBlockedError):
        socket.create_connection(("192.0.2.1", 9), timeout=1)


def test_loopback_allowed():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
            conn, _ = server.accept()
            conn.close()
            assert client.getpeername()[0] == "127.0.0.1"
