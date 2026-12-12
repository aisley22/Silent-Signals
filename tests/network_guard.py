"""Network guard for ordinary tests.

Blocks every connection to a non-loopback host, whichever client is used.
Loopback (localhost, 127.0.0.0/8, ::1) and AF_UNIX sockets stay allowed:
on Windows asyncio/anyio create a loopback socket pair, and tests may run
a local server.

Inventory of network-capable clients (task 2.1):
- requests 2.34.2 on urllib3 2.7.0: the only client used by the app
  (app/data_fetcher.py). Tests import it for exception types and patch
  requests.get.
- httpx 0.28.1: only through Starlette's TestClient, whose transport is
  in-process ASGI (no sockets).
- urllib.request, http.client, ftplib, smtplib, xmlrpc, websockets, grpc,
  aiohttp: not imported by app/ or tests/.
- Installed but not imported: websockets, websocket-client, grpcio, pyzmq.

Layers: socket.connect / connect_ex / getaddrinfo / create_connection,
requests adapter, httpx transports, urllib3 and http.client connections.

Limit: C-extension sockets (grpcio, pyzmq) bypass Python-level patching and
cannot be blocked here. tests/test_no_unguarded_clients.py scans imports to
catch any future use.

NetworkBlockedError subclasses RuntimeError, not OSError, because urllib3
turns OSError into connection errors that the application would swallow.
"""

import http.client
import ipaddress
import socket

import httpx
import pytest
import requests.adapters
import urllib3.connection
from urllib.parse import urlparse


class NetworkBlockedError(RuntimeError):
    """Raised when a test tries to reach a non-loopback host."""


def is_loopback_host(host) -> bool:
    """Return True if host is a loopback name or address.

    None means "no host" (for example getaddrinfo(None, port)) and is allowed.
    """
    if host is None:
        return True
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("ascii", errors="replace")
    host = str(host).strip().strip("[]").lower().rstrip(".")
    if host == "":
        return True
    if host == "localhost":
        return True
    host = host.split("%", 1)[0]  # IPv6 zone id
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_loopback


def install_guard(monkeypatch) -> list:
    """Install all guard layers. Returns the list of recorded attempts."""
    attempts: list = []

    def check(client, host):
        if is_loopback_host(host):
            return
        attempts.append((client, host))
        raise NetworkBlockedError(
            f"Real network access is blocked in tests: {client} -> {host}"
        )

    # Capture originals before patching anything.
    orig_connect = socket.socket.connect
    orig_connect_ex = socket.socket.connect_ex
    orig_getaddrinfo = socket.getaddrinfo
    orig_create_connection = socket.create_connection
    orig_adapter_send = requests.adapters.HTTPAdapter.send
    orig_httpx_send = httpx.HTTPTransport.handle_request
    orig_httpx_async_send = httpx.AsyncHTTPTransport.handle_async_request
    orig_u3_connect = urllib3.connection.HTTPConnection.connect
    orig_u3s_connect = urllib3.connection.HTTPSConnection.connect
    orig_hc_connect = http.client.HTTPConnection.connect
    orig_hcs_connect = http.client.HTTPSConnection.connect

    def address_host(address):
        if isinstance(address, (tuple, list)) and address:
            return address[0]
        return address

    def guarded_connect(self, address, *args, **kwargs):
        if self.family != getattr(socket, "AF_UNIX", object()):
            check("socket.connect", address_host(address))
        return orig_connect(self, address, *args, **kwargs)

    def guarded_connect_ex(self, address, *args, **kwargs):
        if self.family != getattr(socket, "AF_UNIX", object()):
            check("socket.connect_ex", address_host(address))
        return orig_connect_ex(self, address, *args, **kwargs)

    def guarded_getaddrinfo(host, *args, **kwargs):
        check("socket.getaddrinfo", host)
        return orig_getaddrinfo(host, *args, **kwargs)

    def guarded_create_connection(address, *args, **kwargs):
        check("socket.create_connection", address_host(address))
        return orig_create_connection(address, *args, **kwargs)

    def guarded_adapter_send(self, request, *args, **kwargs):
        check("requests", urlparse(request.url).hostname)
        return orig_adapter_send(self, request, *args, **kwargs)

    def guarded_httpx_send(self, request, *args, **kwargs):
        check("httpx", request.url.host)
        return orig_httpx_send(self, request, *args, **kwargs)

    async def guarded_httpx_async_send(self, request, *args, **kwargs):
        check("httpx (async)", request.url.host)
        return await orig_httpx_async_send(self, request, *args, **kwargs)

    def guarded_u3_connect(self, *args, **kwargs):
        check("urllib3", self.host)
        return orig_u3_connect(self, *args, **kwargs)

    def guarded_u3s_connect(self, *args, **kwargs):
        check("urllib3 (https)", self.host)
        return orig_u3s_connect(self, *args, **kwargs)

    def guarded_hc_connect(self, *args, **kwargs):
        check("http.client", self.host)
        return orig_hc_connect(self, *args, **kwargs)

    def guarded_hcs_connect(self, *args, **kwargs):
        check("http.client (https)", self.host)
        return orig_hcs_connect(self, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    monkeypatch.setattr(socket, "create_connection", guarded_create_connection)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", guarded_adapter_send)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", guarded_httpx_send)
    monkeypatch.setattr(
        httpx.AsyncHTTPTransport, "handle_async_request", guarded_httpx_async_send
    )
    monkeypatch.setattr(urllib3.connection.HTTPConnection, "connect", guarded_u3_connect)
    monkeypatch.setattr(
        urllib3.connection.HTTPSConnection, "connect", guarded_u3s_connect
    )
    monkeypatch.setattr(http.client.HTTPConnection, "connect", guarded_hc_connect)
    monkeypatch.setattr(http.client.HTTPSConnection, "connect", guarded_hcs_connect)
    return attempts


def format_attempts(attempts) -> str:
    """One line per recorded attempt."""
    return "\n".join(f"  {client} -> {target}" for client, target in attempts)


def check_no_blocked_attempts(attempts) -> None:
    """Fail the current test if any blocked attempt was recorded."""
    if attempts:
        pytest.fail(
            "Blocked network attempts during test:\n" + format_attempts(attempts),
            pytrace=False,
        )
