"""FastAPI application factory and global secret-safe exception handlers."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.adapters.exceptions import SimulatedSystemError
from app.api.router import api_router
from app.api.v1.health import router as health_router
from app.core.config import get_settings
from app.db.session import (
    SessionLocal,
    dispose_analytics_engine,
    engine,
    get_analytics_engine,
)
from app.observability import (
    ObservabilityMiddleware,
    configure_logging,
    init_langfuse,
    init_telemetry,
    instrument_fastapi_app,
    instrument_httpx,
    instrument_sqlalchemy_engine,
    shutdown_langfuse,
    shutdown_telemetry,
)
from app.schemas.common import ErrorDetail, ErrorResponse
from app.services.mcp_config_sync_service import MCPConfigSyncService

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(_application: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(
        service_name=settings.otel_service_name,
        environment=settings.app_env,
        level=settings.log_level,
        log_format=settings.log_format,
    )
    settings.validate_startup()
    init_telemetry(settings)
    instrument_sqlalchemy_engine(engine, db_role="runtime")
    if settings.analytics_database_url:
        try:
            ana_engine = get_analytics_engine(settings=settings)
            instrument_sqlalchemy_engine(ana_engine, db_role="analytics")
        except Exception as exc:
            logger.warning(
                "Analytics engine pool initialization failed.",
                extra={
                    "event": "analytics.engine.init_failed",
                    "error_type": type(exc).__name__,
                },
            )
    instrument_httpx()
    init_langfuse(settings)

    if settings.mcp_sync_on_startup and settings.mcp_servers_config_path:
        db = SessionLocal()
        try:
            MCPConfigSyncService(settings=settings).sync_from_file(db)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception(
                "Startup MCP config synchronization failed.",
                extra={"event": "mcp.startup_sync.failed", "operation": "mcp_sync_on_startup"},
            )
        finally:
            db.close()
    try:
        yield
    finally:
        dispose_analytics_engine()
        shutdown_langfuse()
        shutdown_telemetry()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    application = FastAPI(
        title="Autonomous AI Store Manager API",
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=_lifespan,
    )
    application.add_middleware(ObservabilityMiddleware)
    instrument_fastapi_app(application)

    @application.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        if isinstance(exc.detail, dict) and "code" in exc.detail and "message" in exc.detail:
            err = ErrorDetail(
                code=str(exc.detail["code"]),
                message=str(exc.detail["message"]),
                details=exc.detail.get("details"),
            )
        else:
            err = ErrorDetail(
                code=f"HTTP_{exc.status_code}",
                message=str(exc.detail) if exc.detail else "Request failed.",
            )
        payload = ErrorResponse(error=err).model_dump()
        return JSONResponse(status_code=exc.status_code, content=payload)

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        sanitized_errors: list[dict[str, Any]] = [
            {"loc": err.get("loc"), "msg": err.get("msg"), "type": err.get("type")}
            for err in exc.errors()
        ]
        payload = ErrorResponse(
            error=ErrorDetail(
                code="VALIDATION_ERROR",
                message="Request validation failed.",
                details=sanitized_errors,
            )
        ).model_dump()
        return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=payload)

    @application.exception_handler(SimulatedSystemError)
    async def simulated_system_exception_handler(
        _request: Request, exc: SimulatedSystemError
    ) -> JSONResponse:
        payload = ErrorResponse(
            error=ErrorDetail(
                code=exc.code,
                message=exc.message,
                details=exc.details,
            )
        ).model_dump()
        return JSONResponse(status_code=exc.status_code, content=payload)

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        # Never expose internal tracebacks, DB credentials, or connection strings
        route = request.scope.get("route")
        route_template = getattr(route, "path", None) or "unmatched"
        logger.error(
            "Unhandled application exception.",
            exc_info=exc,
            extra={
                "event": "http.request.unhandled_exception",
                "operation": f"{request.method} {route_template}",
                "http_method": request.method,
                "route": route_template,
            },
        )
        payload = ErrorResponse(
            error=ErrorDetail(
                code="INTERNAL_SERVER_ERROR",
                message="An unexpected internal error occurred.",
            )
        ).model_dump()
        return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=payload)

    application.include_router(health_router)
    application.include_router(api_router)
    return application


app = create_app()
