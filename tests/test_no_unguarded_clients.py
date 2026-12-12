"""Fail when a file imports a network client the guard does not know about.

If this test fails, you added a new network client. Update
tests/network_guard.py (add a guard layer) and its inventory docstring, then
add the file to ALLOWED below.

Limit: a client built on C extensions with its own sockets (grpcio, pyzmq)
cannot be blocked by the Python-level guard. The project imports none.
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

NETWORK_MODULES = {
    "requests", "urllib3", "httpx", "httpcore", "aiohttp", "websockets",
    "websocket", "grpc", "urllib.request", "http.client", "socket", "ftplib",
    "smtplib", "xmlrpc", "ssl",
}

NEVER_IMPORTED = {"grpc", "aiohttp", "websockets", "websocket"}

# repo-relative path -> network modules that file may import
ALLOWED = {
    "app/data_fetcher.py": {"requests"},
    "tests/http_fakes.py": {"requests"},
    "tests/live_support.py": {"requests"},
    "tests/test_live_support.py": {"requests"},
    "tests/test_api_integration.py": {"requests"},
    "tests/test_data_fetcher.py": {"requests"},
    "tests/test_integration_http.py": {"requests"},
    "tests/network_guard.py": {"http.client", "socket", "httpx", "requests", "urllib3"},
    "tests/test_network_guard.py": {
        "http.client", "socket", "httpx", "requests", "urllib3", "urllib.request",
    },
}


def python_files():
    for folder in ("app", "tests"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            if "__pycache__" not in path.parts:
                yield path


def imported_names(path):
    """Return every dotted module name a file imports (nested imports too)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
            # "from urllib import request" means urllib.request
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def network_imports(path):
    """Return the network modules a file imports, e.g. {"requests"}."""
    found = set()
    for name in imported_names(path):
        for module in NETWORK_MODULES:
            if name == module or name.startswith(module + "."):
                found.add(module)
    return found


def relative(path):
    return path.relative_to(ROOT).as_posix()


def test_the_scanner_finds_the_known_clients():
    # Guards against a scanner that silently finds nothing.
    assert "requests" in network_imports(ROOT / "app" / "data_fetcher.py")


def test_no_file_imports_an_unlisted_network_client():
    problems = []
    for path in python_files():
        extra = network_imports(path) - ALLOWED.get(relative(path), set())
        if extra:
            problems.append(f"{relative(path)} imports {sorted(extra)}")
    assert not problems, (
        "New network client found. Update tests/network_guard.py and its "
        "inventory docstring, then ALLOWED in this file:\n" + "\n".join(problems)
    )


def test_allow_list_has_no_stale_entries():
    for name, modules in ALLOWED.items():
        path = ROOT / name
        assert path.exists(), f"{name} is listed but no longer exists"
        unused = modules - network_imports(path)
        assert not unused, f"{name} no longer imports {sorted(unused)}"


@pytest.mark.parametrize("module", sorted(NEVER_IMPORTED))
def test_unblockable_clients_are_never_imported(module):
    users = [relative(p) for p in python_files() if module in network_imports(p)]
    assert not users, f"{module} cannot be fully guarded but is imported by {users}"
