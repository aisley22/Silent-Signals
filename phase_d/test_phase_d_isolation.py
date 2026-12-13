"""Isolation tests: phase_d must stay separate from the production application.

Covers Requirements 1.5, 1.6, 2.2-2.4, 5.3, 5.7 and 14.3. The scan approach is
copied from tests/test_no_unguarded_clients.py, which only scans app/ and tests/.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PHASE_D = ROOT / "phase_d"

ALLOWED_APP_MODULES = {"app.classifier", "app.recommendations", "app.validation"}

NETWORK_MODULES = {
    "requests", "urllib3", "httpx", "httpcore", "aiohttp", "websockets",
    "websocket", "grpc", "urllib.request", "http.client", "socket", "ftplib",
    "smtplib", "xmlrpc", "ssl",
}

# repo-relative path -> network modules that file may import
NETWORK_ALLOWED = {
    "phase_d/test_phase_d_support_smoke.py": {"socket"},
}
DOWNLOAD_MODULE = "phase_d/download.py"


def phase_d_files():
    for path in sorted(PHASE_D.rglob("*.py")):
        if "__pycache__" not in path.parts:
            yield path


def app_files():
    for path in sorted((ROOT / "app").rglob("*.py")):
        if "__pycache__" not in path.parts:
            yield path


def relative(path):
    return path.relative_to(ROOT).as_posix()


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
    found = set()
    for name in imported_names(path):
        for module in NETWORK_MODULES:
            if name == module or name.startswith(module + "."):
                found.add(module)
    return found


def app_imports(path):
    """Return the `app` modules a file imports, reduced to app.<module>."""
    found = set()
    for name in imported_names(path):
        parts = name.split(".")
        if parts[0] == "app":
            found.add(".".join(parts[:2]))
    return found


def test_scanner_finds_known_imports():
    # Guards against scanners that silently find nothing.
    assert "requests" in network_imports(ROOT / "app" / "data_fetcher.py")
    assert app_imports(ROOT / "app" / "api.py")
    assert list(phase_d_files())


def test_phase_d_imports_only_allowed_app_modules():
    problems = []
    for path in phase_d_files():
        extra = app_imports(path) - ALLOWED_APP_MODULES
        if extra:
            problems.append(f"{relative(path)} imports {sorted(extra)}")
    assert not problems, "\n".join(problems)


def test_app_never_mentions_phase_d():
    problems = [
        relative(path)
        for path in app_files()
        if "phase_d" in path.read_text(encoding="utf-8")
    ]
    assert not problems, f"app/ must not reference phase_d: {problems}"


def test_dockerfile_copies_no_phase_d():
    lines = (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
    copies = [ln for ln in lines if re.match(r"\s*(COPY|ADD)\b", ln, re.IGNORECASE)]
    assert copies, "scanner found no COPY lines in the Dockerfile"
    assert not [ln for ln in copies if "phase_d" in ln]


def test_phase_d_requirements_file_is_lower_bounded_and_extends_dev_only():
    text = (PHASE_D / "requirements-phase-d.txt").read_text(encoding="utf-8")
    assert "requirements.txt" not in text
    option_lines = []
    packages = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        (option_lines if line.startswith("-") else packages).append(line)
    assert option_lines == ["-r ../requirements-dev.txt"]
    assert packages, "the file lists no packages"
    for line in packages:
        assert ">=" in line, f"no lower bound (>=) for: {line}"


def test_only_download_module_and_allowed_files_import_network_clients():
    problems = []
    for path in phase_d_files():
        name = relative(path)
        if name == DOWNLOAD_MODULE:
            continue
        extra = network_imports(path) - NETWORK_ALLOWED.get(name, set())
        if extra:
            problems.append(f"{name} imports {sorted(extra)}")
    assert not problems, "\n".join(problems)
