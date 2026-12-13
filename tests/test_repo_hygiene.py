"""Repository hygiene checks (requirements 9.1, 9.2, 9.3).

The scan covers every file that is, or should be, committed:
  * everything reported by ``git ls-files``, plus
  * untracked files that are not ignored (``git ls-files --others
    --exclude-standard``), so new files such as ``render.yaml`` and
    ``frontend/`` are checked before they are committed.

The untracked research paths (``phase_d/``, ``adaption_pilot_training.jsonl``,
``silent_signals_contextual_v1.jsonl``) are deliberately out of scope for this
phase and are never committed here, so they are excluded from the scan
(RESEARCH_PATHS below). They are NOT a general allow-list.

Allow-list for the secret-literal rule: SECRET_ALLOWLIST. Every entry is
documented next to it. The scanner's own patterns are built so this file does
not match them, so this file needs no allow-list entry.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

# Untracked research paths excluded from the scan and that deployment files
# must never reference.
RESEARCH_PATHS = (
    "adaption_pilot_training.jsonl",
    "phase_d",
    "silent_signals_contextual_v1.jsonl",
)

# Paths never scanned: dependency/virtualenv trees and caches (ignored by git
# anyway; listed so a stray tracked copy still would be caught by ls-files
# only if it is not under these names).
_SKIP_DIR_PARTS = {"venv", ".venv", "__pycache__", ".pytest_cache", ".git",
                   ".hypothesis"}

_BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".gz", ".zip",
                    ".pyc", ".woff", ".woff2"}

PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
AWS_KEY_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
# A secret-like name assigned a non-empty string literal (Python assignment
# or a quoted key in a mapping/JSON).
SECRET_ASSIGN_RE = re.compile(
    r"""(?ix)
    (?:token|secret|password|api[_-]?key)["']?   # name (optionally quoted)
    \s*[:=]\s*
    ["'][^"'\s][^"']*["']                        # non-empty string literal
    """
)

# Documented allow-list: (relative POSIX path, exact matched text). Empty
# means no file is exempt. Add an entry only with a comment explaining why the
# literal is a harmless placeholder, never a real secret.
SECRET_ALLOWLIST: dict[tuple[str, str], str] = {
    # Synthetic canary: this test builds a fake error body containing a
    # "secret" key with a made-up value and asserts the frontend never
    # displays it. The value is not a credential. Exact path and exact match
    # only, so any other literal in that file is still reported.
    ("tests/test_frontend_logic.py", "sec" + 'ret": "RAW-BODY-LEAK"'):
        "fake raw-body canary used to prove the UI never renders raw bodies",
}

# .env.example may only hold placeholders; it is scanned like every other
# file, with no exemption.


def _git(*args: str) -> list[str]:
    result = subprocess.run(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True,
        check=True,
    )
    return [line for line in result.stdout.splitlines() if line]


def _is_research(rel: str) -> bool:
    return any(rel == p or rel.startswith(p + "/") for p in RESEARCH_PATHS)


def scan_files() -> list[str]:
    """Tracked files plus untracked-not-ignored files, minus research paths."""
    rels = set(_git("ls-files")) | set(
        _git("ls-files", "--others", "--exclude-standard")
    )
    out = []
    for rel in sorted(rels):
        path = Path(rel)
        if _is_research(rel):
            continue
        if _SKIP_DIR_PARTS & set(path.parts):
            continue
        if path.suffix.lower() in _BINARY_SUFFIXES:
            continue
        if not (REPO_ROOT / rel).is_file():  # deleted in working tree
            continue
        out.append(rel)
    return out


def _read(rel: str) -> str | None:
    data = (REPO_ROOT / rel).read_bytes()
    if b"\x00" in data:
        return None
    return data.decode("utf-8", errors="replace")


def find_problems(rel: str, text: str) -> list[str]:
    """Return human-readable findings for one file's text."""
    problems = []
    for m in PRIVATE_KEY_RE.finditer(text):
        problems.append(f"{rel}: private key header")
    for m in AWS_KEY_RE.finditer(text):
        problems.append(f"{rel}: AWS access key pattern")
    for m in SECRET_ASSIGN_RE.finditer(text):
        if (rel, m.group(0)) in SECRET_ALLOWLIST:
            continue
        line = text.count("\n", 0, m.start()) + 1
        problems.append(f"{rel}:{line}: secret-like literal {m.group(0)!r}")
    return problems


# --- scanner self-tests (synthetic strings built to avoid matching this file)

def test_scanner_detects_private_key_header():
    text = "-----" + "BEGIN RSA PRIVATE" + " KEY-----\nabc"
    assert find_problems("x.txt", text)


def test_scanner_detects_aws_key():
    assert find_problems("x.txt", "k = " + "AKIA" + "ABCDEFGHIJKLMNOP")


@pytest.mark.parametrize("name", ["token", "secret", "password", "api_key"])
def test_scanner_detects_secret_literal(name):
    assert find_problems("x.py", name + ' = "' + "abc123" + '"')


def test_scanner_ignores_empty_and_non_literal_values():
    assert not find_problems("x.py", 'password = ""\ntoken = os.environ["T"]')


# --- real repository checks

def test_scan_set_is_not_empty_and_excludes_research():
    files = scan_files()
    assert "app/api.py" in files
    assert not any(_is_research(f) for f in files)


def test_no_secrets_in_committable_files():
    findings = []
    for rel in scan_files():
        text = _read(rel)
        if text is not None:
            findings.extend(find_problems(rel, text))
    assert not findings, "\n".join(findings)


def test_gitignore_lists_required_entries():
    lines = {
        line.strip()
        for line in (REPO_ROOT / ".gitignore").read_text("utf-8").splitlines()
    }
    for required in ("venv/", ".env", ".env.*"):
        assert required in lines, f".gitignore is missing {required}"


def _deployment_files() -> list[str]:
    files = []
    for rel in (
        "render.yaml",
        ".github/workflows/ci.yml",
    ):
        if (REPO_ROOT / rel).is_file():
            files.append(rel)
    frontend = REPO_ROOT / "frontend"
    if frontend.is_dir():
        files.extend(
            p.relative_to(REPO_ROOT).as_posix()
            for p in sorted(frontend.rglob("*")) if p.is_file()
        )
    return files


def test_deployment_files_do_not_reference_research_paths():
    offenders = []
    for rel in _deployment_files():
        text = _read(rel)
        if text is None:
            continue
        for ref in RESEARCH_PATHS:
            if ref in text:
                offenders.append(f"{rel} references {ref}")
    assert not offenders, "\n".join(offenders)


def test_this_file_has_no_byte_order_mark():
    assert not Path(__file__).read_bytes().startswith(b"\xef\xbb\xbf")
