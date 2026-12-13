"""Production-safety checks: debug mode must never be enabled (Requirements 4.1, 4.6)."""

from pathlib import Path

from app.api import app, create_app

APP_DIR = Path(__file__).resolve().parent.parent / "app"
FORBIDDEN = "debug" + "=True"


def test_app_debug_is_false():
    assert app.debug is False
    assert create_app().debug is False


def test_no_app_source_file_enables_debug():
    offenders = [
        str(path.relative_to(APP_DIR))
        for path in APP_DIR.rglob("*")
        if path.is_file()
        and path.suffix in {".py", ".txt", ".cfg", ".toml", ".ini", ".yaml", ".yml", ".json"}
        and FORBIDDEN in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert offenders == []
