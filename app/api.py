"""FastAPI application: exposes the environment report over HTTP.

Start it from the repository root with:  uvicorn app.api:app --reload
"""

import logging

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import pipeline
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


def _error(status_code, code, message):
    """Build an error response in the shape {"error": {"code", "message"}}."""
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


def create_app():
    """Create the FastAPI application with its routes and error handlers."""
    app = FastAPI(
        title="Silent Signals API",
        description="Environmental report and recommendations for a location.",
        version="0.1.0",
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

    return app


app = create_app()
