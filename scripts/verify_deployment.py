"""Standard-library check of a deployed Silent Signals backend and frontend.

Usage:
    python scripts/verify_deployment.py --backend-url URL [--frontend-url URL]
                                        [--lat 52.52] [--lon 13.41]

Prints one PASS, FAIL or SKIP line per check and exits 0 only when no check
failed. At most one request (/report) reaches the upstream Open-Meteo service.
"""

import argparse
import json
import sys
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

SAMPLE_LATITUDE = 52.52
SAMPLE_LONGITUDE = 13.41
REQUIRED_REPORT_KEYS = ("latitude", "longitude", "current", "hourly", "warnings")
UNMATCHED_ORIGIN = "https://example.invalid"
REQUEST_TIMEOUT_SECONDS = 60


def fetch(url, headers=None, opener=urlopen, timeout=REQUEST_TIMEOUT_SECONDS):
    """GET url and return (status, headers, body_bytes).

    HTTP error statuses are returned, not raised. Network failures raise.
    """
    request = Request(url, headers=headers or {}, method="GET")
    try:
        with opener(request, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read()
    except HTTPError as exc:
        try:
            body = exc.read()
        finally:
            exc.close()
        return exc.code, dict(exc.headers or {}), body


def _header(headers, name):
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return None


def _json(body):
    return json.loads(body.decode("utf-8"))


def _origin_of(url):
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


class _Reporter:
    def __init__(self, out):
        self.out = out
        self.failed = 0

    def record(self, status, name, detail):
        if status == "FAIL":
            self.failed += 1
        print(f"{status} {name}: {detail}", file=self.out)

    def run(self, name, check):
        """Run check() -> (ok, detail); any exception becomes a FAIL line."""
        try:
            ok, detail = check()
        except Exception as exc:  # noqa: BLE001 - report, do not crash the run
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.record("PASS" if ok else "FAIL", name, detail)
        return ok


def run_checks(backend_url, frontend_url=None, lat=SAMPLE_LATITUDE,
               lon=SAMPLE_LONGITUDE, fetcher=fetch, out=None):
    """Run every check and return the number of failed checks.

    fetcher(url, headers) must return (status, headers, body_bytes).
    """
    out = out if out is not None else sys.stdout
    reporter = _Reporter(out)
    backend = backend_url.rstrip("/")
    frontend = frontend_url.rstrip("/") if frontend_url else None

    def check_health():
        status, _, body = fetcher(f"{backend}/health", {})
        if status != 200:
            return False, f"expected status 200, got {status}"
        data = _json(body)
        if data != {"status": "ok"}:
            return False, f"unexpected body {data!r}"
        return True, "200 {'status': 'ok'}"

    def check_report():
        url = f"{backend}/report?latitude={lat}&longitude={lon}"
        status, _, body = fetcher(url, {})
        if status in (502, 504):
            code = "unknown"
            try:
                code = _json(body)["error"]["code"]
            except Exception:  # noqa: BLE001 - body may not be an envelope
                pass
            return False, f"upstream unreachable (status {status}, code {code}); not an application failure"
        if status != 200:
            return False, f"expected status 200, got {status}"
        data = _json(body)
        if not isinstance(data, dict):
            return False, "body is not a JSON object"
        missing = [key for key in REQUIRED_REPORT_KEYS if key not in data]
        if missing:
            return False, f"missing keys {missing}"
        return True, f"200 with keys {list(REQUIRED_REPORT_KEYS)}"

    def check_frontend():
        status, _, body = fetcher(f"{frontend}/", {})
        if status != 200:
            return False, f"expected status 200, got {status}"
        if "Silent Signals" not in body.decode("utf-8", errors="replace"):
            return False, "page does not contain 'Silent Signals'"
        return True, "200 and contains 'Silent Signals'"

    def check_cors_echo():
        origin = _origin_of(frontend)
        status, headers, _ = fetcher(f"{backend}/health", {"Origin": origin})
        allowed = _header(headers, "Access-Control-Allow-Origin")
        if allowed != origin:
            return False, f"Access-Control-Allow-Origin is {allowed!r}, expected {origin!r}"
        return True, f"Access-Control-Allow-Origin echoes {origin}"

    def check_cors_absent():
        status, headers, _ = fetcher(f"{backend}/health", {"Origin": UNMATCHED_ORIGIN})
        allowed = _header(headers, "Access-Control-Allow-Origin")
        if allowed is not None:
            return False, f"unexpected Access-Control-Allow-Origin {allowed!r}"
        return True, f"no Access-Control-Allow-Origin for {UNMATCHED_ORIGIN}"

    reporter.run("backend /health", check_health)
    reporter.run("backend /report", check_report)
    if frontend:
        reporter.run("frontend root", check_frontend)
        reporter.run("cors allowed origin", check_cors_echo)
        reporter.run("cors unmatched origin", check_cors_absent)
    else:
        for name in ("frontend root", "cors allowed origin", "cors unmatched origin"):
            reporter.record("SKIP", name, "no --frontend-url given")
    return reporter.failed


def build_parser():
    parser = argparse.ArgumentParser(
        description="Verify a running Silent Signals deployment (stdlib only)."
    )
    parser.add_argument("--backend-url", required=True, help="Backend base URL")
    parser.add_argument("--frontend-url", default=None, help="Frontend base URL (optional)")
    parser.add_argument("--lat", type=float, default=SAMPLE_LATITUDE,
                        help="Latitude for /report (default: %(default)s)")
    parser.add_argument("--lon", type=float, default=SAMPLE_LONGITUDE,
                        help="Longitude for /report (default: %(default)s)")
    return parser


def main(argv=None, fetcher=fetch, out=None):
    args = build_parser().parse_args(argv)
    failed = run_checks(args.backend_url, args.frontend_url, args.lat, args.lon,
                        fetcher=fetcher, out=out)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
