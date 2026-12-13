"""FastAPI application: exposes the environment report over HTTP.

Start it from the repository root with:  uvicorn app.api:app --reload
"""

import logging
from contextlib import asynccontextmanager
from http import HTTPStatus

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import pipeline
from app.config import get_settings
from app.errors import (
    AllSourcesUnavailableError,
    ConfigurationError,
    DataFetchError,
    FetchTimeoutError,
    InvalidCoordinatesError,
)
from app.models import EnvironmentReport, ErrorResponse

# Logging handlers and levels are set up by the server, not here.
logger = logging.getLogger("silent_signals.api")

# Error responses shown in the OpenAPI docs for /report.
ERROR_RESPONSES = {
    422: {"model": ErrorResponse, "description": "Invalid or missing coordinates."},
    500: {"model": ErrorResponse, "description": "Server configuration error."},
    502: {"model": ErrorResponse, "description": "Upstream data service failed."},
    504: {"model": ErrorResponse, "description": "Upstream data services timed out."},
}


# Every error code the API can return.
ERROR_CODES = (
    "invalid_request",
    "invalid_coordinates",
    "configuration_error",
    "upstream_timeout",
    "upstream_unavailable",
    "upstream_error",
    "not_found",
    "method_not_allowed",
    "http_error",
    "internal_error",
)

# Fixed text for unexpected errors: never include exception details.
INTERNAL_MESSAGE = "An internal error occurred."


def _error(status_code, code, message, headers=None):
    """Build an error response in the shape {"error": {"code", "message"}}."""
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
        headers=headers,
    )


def _status_phrase(status_code):
    """Standard text for an HTTP status, e.g. 404 -> "Not Found"."""
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return "Error"


def create_app():
    """Create the FastAPI application with its routes and error handlers."""
    @asynccontextmanager
    async def lifespan(app):
        # Check the settings once at startup so a bad value stops the server
        # early. The server logs the failed startup itself, so we do not.
        get_settings()  # raises ConfigurationError for an invalid setting
        yield

    app = FastAPI(
        title="Silent Signals API",
        description="Environmental report and recommendations for a location.",
        version="0.1.0",
        lifespan=lifespan,
    )

    # Read the settings once. An invalid value must not fail here: the lifespan
    # check above reports it at startup, so we just skip CORS in that case.
    try:
        cors_origins = get_settings().cors_origins
    except ConfigurationError:
        cors_origins = ()
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(cors_origins),
            allow_methods=["GET", "OPTIONS"],
            allow_credentials=False,
        )

    @app.get("/health", tags=["system"], summary="Health check")
    def health():
        # No pipeline call and no network access here.
        return {"status": "ok"}

    # A plain `def` (not `async def`): the fetcher uses blocking HTTP calls, so
    # FastAPI runs this function in a worker thread.
    @app.get(
        "/report",
        response_model=EnvironmentReport,
        tags=["report"],
        summary="Environment report for a location",
        description=(
            "Returns current conditions, hourly analysis and recommendations. "
            "Latitude must be from -90 to 90 and longitude from -180 to 180. "
            "If only one data source fails, the response is still 200 and the "
            "problem is listed in `warnings`."
        ),
        responses=ERROR_RESPONSES,
    )
    def get_report(
        latitude: float = Query(..., description="Latitude, -90 to 90"),
        longitude: float = Query(..., description="Longitude, -180 to 180"),
    ):
        # The range check happens in the pipeline, so the rules live in one place.
        report = pipeline.get_environment_report(latitude, longitude)
        if report["warnings"]:
            logger.warning("Report has warnings: %s", report["warnings"])
        return report

    # --- Error handlers: every error uses the same JSON envelope. ---

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(request: Request, exc: RequestValidationError):
        # Name each offending parameter; never echo the raw input.
        problems = []
        for err in exc.errors():
            name = ".".join(str(part) for part in err["loc"][1:])
            problems.append(f"{name}: {err['msg']}")
        return _error(422, "invalid_request", "; ".join(problems))

    @app.exception_handler(InvalidCoordinatesError)
    async def handle_invalid_coordinates(request: Request, exc: InvalidCoordinatesError):
        return _error(422, "invalid_coordinates", str(exc))

    @app.exception_handler(ConfigurationError)
    async def handle_configuration(request: Request, exc: ConfigurationError):
        logger.error("Configuration error", exc_info=exc)
        return _error(500, "configuration_error", "The server is not configured correctly.")

    @app.exception_handler(AllSourcesUnavailableError)
    async def handle_all_unavailable(request: Request, exc: AllSourcesUnavailableError):
        logger.error("All data sources unavailable", exc_info=exc)
        if exc.errors and all(isinstance(e, FetchTimeoutError) for e in exc.errors):
            return _error(
                504,
                "upstream_timeout",
                "The weather and air-quality services did not respond in time.",
            )
        return _error(
            502,
            "upstream_unavailable",
            "The weather and air-quality services are currently unavailable.",
        )

    @app.exception_handler(DataFetchError)
    async def handle_fetch_error(request: Request, exc: DataFetchError):
        # Safety net: the pipeline normally turns single failures into warnings.
        logger.error("Upstream fetch error", exc_info=exc)
        return _error(
            502,
            "upstream_error",
            "The upstream data service returned an unusable response.",
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException):
        # Covers unknown paths (404), wrong methods (405) and other framework
        # errors. The message is fixed text, never exc.detail.
        code = {404: "not_found", 405: "method_not_allowed"}.get(
            exc.status_code, "http_error"
        )
        return _error(
            exc.status_code,
            code,
            _status_phrase(exc.status_code),
            headers=exc.headers,  # keeps the Allow header of a 405
        )

    @app.exception_handler(ResponseValidationError)
    async def handle_response_validation(request: Request, exc: ResponseValidationError):
        # The framework does not re-raise this one, so it is logged here.
        logger.error("Response did not match the model", exc_info=exc)
        return _error(500, "internal_error", INTERNAL_MESSAGE)

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception):
        # No logging here: Starlette re-raises the exception after this
        # handler, and the server logs the traceback.
        return _error(500, "internal_error", INTERNAL_MESSAGE)

    return app


app = create_app()
