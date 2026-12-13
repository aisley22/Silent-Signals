"""Tests for scripts/verify_deployment.py using an injected fake fetcher.

No network access: every request goes to the fake fetcher.
"""

import importlib.util
import io
import json
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "verify_deployment.py"
_spec = importlib.util.spec_from_file_location("verify_deployment_under_test", SCRIPT_PATH)
vd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vd)

BACKEND = "https://api.example.test"
FRONTEND = "https://app.example.test"

GOOD_REPORT = {
    "latitude": 52.52,
    "longitude": 13.41,
    "current": None,
    "hourly": [],
    "warnings": [],
}


def _json(data):
    return json.dumps(data).encode("utf-8")


class FakeFetcher:
    """Routes by URL path; overrides replace the default response for a path."""

    def __init__(self, overrides=None, allowed_origin=FRONTEND, echo_any=False, raises=None):
        self.overrides = overrides or {}
        self.allowed_origin = allowed_origin
        self.echo_any = echo_any
        self.raises = raises or {}
        self.calls = []

    def __call__(self, url, headers=None):
        headers = headers or {}
        self.calls.append((url, dict(headers)))
        key = "report" if "/report" in url else "health" if url.endswith("/health") else "frontend"
        if key in self.raises:
            raise self.raises[key]
        if key in self.overrides:
            return self.overrides[key]
        if key == "health":
            origin = headers.get("Origin")
            resp_headers = {}
            if origin and (self.echo_any or origin == self.allowed_origin):
                resp_headers["access-control-allow-origin"] = origin
            return 200, resp_headers, _json({"status": "ok"})
        if key == "report":
            return 200, {}, _json(GOOD_REPORT)
        return 200, {}, b"<html><h1>Silent Signals</h1></html>"


def run(fetcher, frontend=FRONTEND):
    out = io.StringIO()
    failed = vd.run_checks(BACKEND + "/", frontend, fetcher=fetcher, out=out)
    lines = out.getvalue().strip().splitlines()
    return failed, {line.split(":")[0].split(" ", 1)[1]: line.split(" ", 1)[0] for line in lines}, out.getvalue()


def test_all_checks_pass():
    failed, statuses, _ = run(FakeFetcher())
    assert failed == 0
    assert set(statuses.values()) == {"PASS"}
    assert len(statuses) == 5


def test_report_request_uses_sample_coordinates_and_single_upstream_call():
    fetcher = FakeFetcher()
    run(fetcher)
    report_calls = [c for c in fetcher.calls if "/report" in c[0]]
    assert len(report_calls) == 1
    assert report_calls[0][0] == f"{BACKEND}/report?latitude=52.52&longitude=13.41"


def test_without_frontend_url_skips_frontend_and_cors_checks():
    failed, statuses, _ = run(FakeFetcher(), frontend=None)
    assert failed == 0
    assert statuses == {
        "backend /health": "PASS",
        "backend /report": "PASS",
        "frontend root": "SKIP",
        "cors allowed origin": "SKIP",
        "cors unmatched origin": "SKIP",
    }


@pytest.mark.parametrize(
    "override",
    [
        (500, {}, _json({"status": "ok"})),
        (200, {}, _json({"status": "degraded"})),
        (200, {}, b"not json"),
    ],
)
def test_health_failures(override):
    failed, statuses, _ = run(FakeFetcher({"health": override}))
    assert failed >= 1
    assert statuses["backend /health"] == "FAIL"


@pytest.mark.parametrize(
    "override",
    [
        (404, {}, b"{}"),
        (500, {}, b"{}"),
        (200, {}, _json([1, 2])),
        (200, {}, _json({k: 1 for k in vd.REQUIRED_REPORT_KEYS if k != "warnings"})),
        (200, {}, b"<html>"),
    ],
)
def test_report_failures(override):
    failed, statuses, out = run(FakeFetcher({"report": override}))
    assert statuses["backend /report"] == "FAIL"
    assert failed >= 1
    assert "not an application failure" not in out


def test_report_missing_key_is_named():
    body = {k: 1 for k in vd.REQUIRED_REPORT_KEYS if k != "hourly"}
    _, _, out = run(FakeFetcher({"report": (200, {}, _json(body))}))
    assert "hourly" in out


@pytest.mark.parametrize("status,code", [(502, "UPSTREAM_ERROR"), (504, "UPSTREAM_TIMEOUT")])
def test_upstream_unreachable_is_classified(status, code):
    body = _json({"error": {"code": code, "message": "x"}})
    failed, statuses, out = run(FakeFetcher({"report": (status, {}, body)}))
    assert statuses["backend /report"] == "FAIL"
    assert failed == 1
    assert "upstream unreachable" in out
    assert f"status {status}" in out
    assert code in out


def test_upstream_unreachable_with_non_envelope_body():
    failed, _, out = run(FakeFetcher({"report": (502, {}, b"Bad Gateway")}))
    assert failed == 1
    assert "upstream unreachable" in out
    assert "code unknown" in out


@pytest.mark.parametrize(
    "override",
    [
        (404, {}, b"nope"),
        (200, {}, b"<html>Something else</html>"),
    ],
)
def test_frontend_failures(override):
    failed, statuses, _ = run(FakeFetcher({"frontend": override}))
    assert statuses["frontend root"] == "FAIL"
    assert failed == 1


def test_cors_allowed_origin_not_echoed_fails():
    failed, statuses, _ = run(FakeFetcher(allowed_origin="https://other.test"))
    assert statuses["cors allowed origin"] == "FAIL"
    assert statuses["cors unmatched origin"] == "PASS"
    assert failed == 1


def test_cors_unmatched_origin_echoed_fails():
    failed, statuses, _ = run(FakeFetcher(echo_any=True))
    assert statuses["cors allowed origin"] == "PASS"
    assert statuses["cors unmatched origin"] == "FAIL"
    assert failed == 1


def test_cors_header_name_is_case_insensitive():
    headers = {"Access-Control-Allow-Origin": FRONTEND}
    fetcher = FakeFetcher()
    original = fetcher.__call__

    def wrapped(url, headers_in=None):
        status, h, body = original(url, headers_in)
        if headers_in and headers_in.get("Origin") == FRONTEND:
            return status, headers, body
        return status, h, body

    failed, statuses, _ = run(wrapped)
    assert statuses["cors allowed origin"] == "PASS"
    assert failed == 0


def test_fetcher_exception_becomes_fail_and_run_continues():
    fetcher = FakeFetcher(raises={"health": ConnectionError("refused")})
    failed, statuses, out = run(fetcher)
    assert statuses["backend /health"] == "FAIL"
    assert "ConnectionError" in out
    assert statuses["backend /report"] == "PASS"
    assert failed >= 1


def test_trailing_slashes_are_stripped():
    fetcher = FakeFetcher()
    vd.run_checks(BACKEND + "///", FRONTEND + "/", fetcher=fetcher, out=io.StringIO())
    assert all("//" not in url.split("://", 1)[1] for url, _ in fetcher.calls)


def test_main_exit_status_zero_on_success():
    out = io.StringIO()
    code = vd.main(["--backend-url", BACKEND, "--frontend-url", FRONTEND],
                   fetcher=FakeFetcher(), out=out)
    assert code == 0
    assert "FAIL" not in out.getvalue()


def test_main_exit_status_one_on_failure():
    code = vd.main(["--backend-url", BACKEND],
                   fetcher=FakeFetcher({"health": (500, {}, b"")}), out=io.StringIO())
    assert code == 1


def test_main_exit_status_one_on_upstream_unreachable():
    code = vd.main(["--backend-url", BACKEND],
                   fetcher=FakeFetcher({"report": (504, {}, b"")}), out=io.StringIO())
    assert code == 1


def test_main_skips_do_not_fail_exit_status():
    code = vd.main(["--backend-url", BACKEND], fetcher=FakeFetcher(), out=io.StringIO())
    assert code == 0


def test_main_passes_custom_coordinates():
    fetcher = FakeFetcher()
    vd.main(["--backend-url", BACKEND, "--lat", "10.5", "--lon", "-20.25"],
            fetcher=fetcher, out=io.StringIO())
    assert any("latitude=10.5&longitude=-20.25" in url for url, _ in fetcher.calls)


def test_main_requires_backend_url():
    with pytest.raises(SystemExit) as exc:
        vd.main([], fetcher=FakeFetcher(), out=io.StringIO())
    assert exc.value.code != 0
