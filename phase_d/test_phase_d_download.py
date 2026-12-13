"""Tests for the phase_d/download.py stub (Requirements 5.3-5.6, 4.7).

Documented exception: this file imports ``phase_d.download`` (through
importlib, inside the tests) only to call ``main``. Every other file in
phase_d/ is scanned and must not import it.
"""

import ast
import importlib
from pathlib import Path

PHASE_D_DIR = Path(__file__).resolve().parent
DOWNLOAD = PHASE_D_DIR / "download.py"


def _main():
    return importlib.import_module("phase_d.download").main


def test_exits_nonzero_without_confirm_flag(capsys):
    assert _main()([]) != 0
    assert "--confirm-download" in capsys.readouterr().err


def test_exits_nonzero_with_flag_and_reports_no_approved_source(capsys):
    assert _main()(["--confirm-download"]) != 0
    err = capsys.readouterr().err.lower()
    assert "no approved source" in err
    assert "not occurred" in err


def _imports_download(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name.split(".")[-1] == "download" and a.name.startswith("phase_d")
                   for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == "phase_d.download" or mod.endswith(".download"):
                return True
            if mod in ("phase_d", "") and any(a.name == "download" for a in node.names):
                return True
    return False


def test_no_other_file_imports_download():
    own = Path(__file__).resolve()
    offenders = []
    for path in PHASE_D_DIR.rglob("*.py"):
        if path.resolve() in (DOWNLOAD.resolve(), own):
            continue
        if _imports_download(ast.parse(path.read_text(encoding="utf-8"))):
            offenders.append(path.name)
    assert offenders == []


def test_download_py_has_no_network_import_or_url():
    text = DOWNLOAD.read_text(encoding="utf-8")
    assert "http://" not in text.lower() and "https://" not in text.lower()
    banned = {"requests", "urllib", "urllib3", "httpx", "socket", "http", "aiohttp"}
    imported = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported & banned == set()
