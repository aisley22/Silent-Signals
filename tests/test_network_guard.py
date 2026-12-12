"""Tests for the network guard (tests/network_guard.py).

Every test here already runs under the autouse guard from conftest.py.
For checks that look inside the guard, a test installs a second ("nested")
guard on its own MonkeyPatch. A blocked call stops in the nested guard, so
the outer guard never sees it and the test does not fail at teardown.

External targets are unroutable or reserved names (".invalid", TEST-NET
203.0.113.1). The guard blocks them before any DNS or socket work, so
nothing leaves this machine.
"""

import asyncio
import http.client
import http.server
import socket
import threading
import types
import urllib.request

import httpx
import pytest
import requests
import urllib3
from fastapi.testclient import TestClient

import conftest
import network_guard
from network_guard import (
    NetworkBlockedError,
    check_no_blocked_attempts,
    format_attempts,
    install_guard,
    is_loopback_host,
)

EXTERNAL_IP = "203.0.113.1"  # TEST-NET-3, reserved for documentation


@pytest.fixture
def attempts():
    """Install a nested guard and return its list of recorded attempts."""
    with pytest.MonkeyPatch.context() as mp:
        yield install_guard(mp)


# --- 1. requests ---------------------------------------------------------


def test_requests_get_is_blocked_and_recorded(attempts):
    with pytest.raises(NetworkBlockedError) as info:
        requests.get("https://example.invalid/x")
    assert "example.invalid" in str(info.value)
    assert "requests" in str(info.value)
    assert attempts == [("requests", "example.invalid")]


def test_requests_session_get_is_blocked(attempts):
    with pytest.raises(NetworkBlockedError, match="example.invalid"):
        requests.Session().get("https://example.invalid/x")
    assert attempts[0][0] == "requests"


# --- 2. httpx ------------------------------------------------------------


def test_httpx_client_is_blocked(attempts):
    with pytest.raises(NetworkBlockedError, match="httpx"):
        httpx.Client().get(f"http://{EXTERNAL_IP}/")
    assert attempts == [("httpx", EXTERNAL_IP)]


def test_httpx_async_client_is_blocked(attempts):
    async def call():
        async with httpx.AsyncClient() as client:
            await client.get(f"http://{EXTERNAL_IP}/")

    with pytest.raises(NetworkBlockedError, match="httpx"):
        asyncio.run(call())
    assert attempts == [("httpx (async)", EXTERNAL_IP)]


# --- 3. standard library and urllib3 -------------------------------------


def test_urllib_urlopen_is_blocked(attempts):
    # urlopen wraps OSError, but NetworkBlockedError is not an OSError.
    with pytest.raises(NetworkBlockedError):
        urllib.request.urlopen(f"http://{EXTERNAL_IP}/", timeout=1)
    assert attempts and attempts[0][1] == EXTERNAL_IP


def test_http_client_connection_is_blocked(attempts):
    connection = http.client.HTTPConnection(EXTERNAL_IP, 80, timeout=1)
    with pytest.raises(NetworkBlockedError, match="http.client"):
        connection.request("GET", "/")
    assert attempts == [("http.client", EXTERNAL_IP)]


def test_urllib3_pool_manager_is_blocked(attempts):
    with pytest.raises(NetworkBlockedError):
        urllib3.PoolManager().request("GET", f"http://{EXTERNAL_IP}/")
    assert attempts and attempts[0][1] == EXTERNAL_IP


# --- 4. raw sockets and name lookups -------------------------------------


def test_raw_socket_connect_is_blocked(attempts):
    with socket.socket() as sock:
        with pytest.raises(NetworkBlockedError, match="socket.connect"):
            sock.connect((EXTERNAL_IP, 80))
    assert attempts == [("socket.connect", EXTERNAL_IP)]


def test_socket_connect_ex_raises_instead_of_returning(attempts):
    with socket.socket() as sock:
        with pytest.raises(NetworkBlockedError, match="connect_ex"):
            sock.connect_ex((EXTERNAL_IP, 80))


def test_create_connection_is_blocked(attempts):
    with pytest.raises(NetworkBlockedError, match="create_connection"):
        socket.create_connection((EXTERNAL_IP, 80), timeout=1)


def test_getaddrinfo_for_external_host_is_blocked(attempts):
    with pytest.raises(NetworkBlockedError, match="getaddrinfo"):
        socket.getaddrinfo("example.invalid", 80)
    assert attempts == [("socket.getaddrinfo", "example.invalid")]


# --- 5. loopback keeps working -------------------------------------------


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"hello"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):  # keep test output quiet
        pass


@pytest.fixture
def local_server(monkeypatch):
    """A small HTTP server on 127.0.0.1 in a background thread."""
    # Make sure no proxy setting sends loopback traffic elsewhere.
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_requests_reaches_local_server(local_server):
    assert requests.get(local_server, timeout=5).text == "hello"


def test_httpx_reaches_local_server(local_server):
    with httpx.Client(timeout=5) as client:
        assert client.get(local_server).text == "hello"


def test_urllib_reaches_local_server(local_server):
    with urllib.request.urlopen(local_server, timeout=5) as response:
        assert response.read() == b"hello"


def test_localhost_name_lookup_is_allowed():
    assert socket.getaddrinfo("localhost", 80)


def test_socketpair_works():
    left, right = socket.socketpair()
    with left, right:
        left.sendall(b"x")
        assert right.recv(1) == b"x"


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="no AF_UNIX here")
def test_unix_socket_connect_is_allowed(tmp_path):
    path = str(tmp_path / "s.sock")
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(path)
        server.listen(1)
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(path)  # must not raise NetworkBlockedError


def test_in_process_test_client_works():
    from app.api import app

    assert TestClient(app).get("/health").status_code == 200


# --- 6. is_loopback_host -------------------------------------------------


@pytest.mark.parametrize(
    "host",
    [None, "", "localhost", "LOCALHOST", "127.0.0.1", "127.1.2.3", "::1",
     "[::1]", "::ffff:127.0.0.1", b"localhost"],
)
def test_loopback_hosts_are_allowed(host):
    assert is_loopback_host(host) is True


@pytest.mark.parametrize(
    "host",
    ["8.8.8.8", "example.com", "203.0.113.1", "10.0.0.1",
     "localhost.evil.com", "127.0.0.1.evil.com", "foo.localhost"],
)
def test_other_hosts_are_not_loopback(host):
    assert is_loopback_host(host) is False


# --- 7. teardown semantics -----------------------------------------------


def test_check_passes_without_attempts():
    check_no_blocked_attempts([])  # must not raise


def test_check_fails_and_lists_every_attempt():
    recorded = [("requests", "a.invalid"), ("socket.connect", "10.0.0.1")]
    with pytest.raises(pytest.fail.Exception) as info:
        check_no_blocked_attempts(recorded)
    message = str(info.value)
    assert "requests -> a.invalid" in message
    assert "socket.connect -> 10.0.0.1" in message


def test_format_attempts_has_one_line_per_attempt():
    text = format_attempts([("requests", "a.invalid"), ("httpx", "b.invalid")])
    assert text.splitlines() == ["  requests -> a.invalid", "  httpx -> b.invalid"]


def test_swallowed_error_still_leaves_a_record(attempts):
    try:
        requests.get("https://example.invalid/x")
    except NetworkBlockedError:
        pass  # the application "swallowed" the error
    assert len(attempts) == 1
    with pytest.raises(pytest.fail.Exception):
        check_no_blocked_attempts(attempts)


def test_blocked_error_is_not_an_oserror():
    # urllib3 would turn an OSError into a connection error the app swallows.
    assert not issubclass(NetworkBlockedError, OSError)


# --- 8. expects_blocked_network ------------------------------------------


@pytest.mark.expects_blocked_network
def test_marker_lets_a_blocked_attempt_pass():
    # No nested guard: the outer guard records this and clears it at teardown.
    with pytest.raises(NetworkBlockedError):
        requests.get("https://example.invalid/x")


# --- 9. live tests are exempt --------------------------------------------


def _run_guard_fixture(marker_names):
    """Run the autouse fixture's code with a fake request.

    Returns (connect before, connect after setup) so a test can see whether
    the guard was installed.
    """
    fixture_function = conftest.block_external_network.__wrapped__
    fake_request = types.SimpleNamespace(
        node=types.SimpleNamespace(
            get_closest_marker=lambda name: object() if name in marker_names else None
        )
    )
    before = socket.socket.connect
    with pytest.MonkeyPatch.context() as mp:
        generator = fixture_function(fake_request, mp)
        next(generator)
        after = socket.socket.connect
        with pytest.raises(StopIteration):
            next(generator)
    return before, after


def test_live_marked_tests_get_no_guard():
    before, after = _run_guard_fixture({"live"})
    assert after is before


def test_ordinary_tests_get_the_guard():
    before, after = _run_guard_fixture(set())
    assert after is not before
