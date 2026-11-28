"""FastAPI application entrypoint, middleware, observability, and lifecycle hooks."""

import importlib
import inspect
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

if __package__:
    from .api.routes import router as api_router
    from .config import Settings, get_settings
else:
    from api.routes import router as api_router
    from config import Settings, get_settings


def _load_observability_module() -> Any | None:
    """Attempt to import ``services.observability`` if available."""
    candidates = (
        [f"{__package__}.services.observability", "services.observability"]
        if __package__
        else ["services.observability"]
    )
    for target in candidates:
        try:
            return importlib.import_module(target)
        except ModuleNotFoundError as exc:
            if exc.name and (exc.name == target or target.startswith(f"{exc.name}.")):
                continue
            raise
    return None


_observability_mod = _load_observability_module()
_get_logger_fn = getattr(_observability_mod, "get_logger", None) if _observability_mod else None
_get_request_id_fn = getattr(_observability_mod, "get_request_id", None) if _observability_mod else None
_request_id_middleware_cls = (
    getattr(_observability_mod, "RequestIDMiddleware", None) if _observability_mod else None
)

logger = _get_logger_fn(__name__) if callable(_get_logger_fn) else logging.getLogger(__name__)


def _configure_fallback_observability(settings: Settings) -> None:
    """Configure baseline logging and OpenTelemetry tracer when custom service is absent."""
    log_level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    if settings.ENVIRONMENT.lower() == "production":
        try:
            import google.cloud.logging as gcp_logging

            client = gcp_logging.Client(project=settings.GCP_PROJECT_ID)
            client.setup_logging(log_level=log_level)
        except Exception as exc:
            logger.debug("Cloud Logging setup skipped: %s", exc)

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider

        if not isinstance(trace.get_tracer_provider(), TracerProvider):
            resource = Resource.create({"service.name": settings.APP_NAME})
            trace.set_tracer_provider(TracerProvider(resource=resource))
    except Exception as exc:
        logger.debug("OpenTelemetry tracer setup skipped: %s", exc)


def _setup_observability(app: FastAPI, settings: Settings) -> None:
    """Initialize observability providers via ``services.observability`` or fallback."""
    setup_fn = getattr(_observability_mod, "setup_observability", None) if _observability_mod else None
    if callable(setup_fn):
        params = inspect.signature(setup_fn).parameters
        if "service_name" in params:
            setup_fn(
                service_name=settings.APP_NAME,
                project_id=settings.GCP_PROJECT_ID,
                log_level=settings.LOG_LEVEL,
            )
        elif len(params) == 1:
            setup_fn(app)
        else:
            setup_fn()
    else:
        _configure_fallback_observability(settings)


def _instrument_app(app: FastAPI) -> None:
    """Attach FastAPI OpenTelemetry ASGI instrumentation if available."""
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app)
    except Exception as exc:
        logger.debug("FastAPI OpenTelemetry instrumentation skipped: %s", exc)


class ErrorHandlingMiddleware(BaseHTTPMiddleware):
    """Middleware that captures unhandled HTTP exceptions, logs them, and returns JSON 500."""

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        active_request_id = _get_request_id_fn() if callable(_get_request_id_fn) else None
        request_id = active_request_id or request.headers.get("X-Request-ID") or uuid4().hex
        try:
            response = await call_next(request)
            response.headers.setdefault("X-Request-ID", request_id)
            return response
        except Exception as exc:
            try:
                from opentelemetry import trace

                span = trace.get_current_span()
                if span is not None and span.is_recording():
                    span.record_exception(exc)
            except Exception:
                pass

            logger.exception(
                "Unhandled exception during %s %s (request_id=%s)",
                request.method,
                request.url.path,
                request_id,
            )
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={
                    "detail": "Internal server error",
                    "request_id": request_id,
                    "path": request.url.path,
                },
                headers={"X-Request-ID": request_id},
            )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage FastAPI startup and shutdown lifecycle."""
    logger.info("NiftyAI Backend started")
    try:
        yield
    finally:
        logger.info("NiftyAI Backend shutting down")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()

    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="Indian Stock Market Trading Analysis API (NSE Nifty 50 stocks only)",
        lifespan=lifespan,
    )

    _setup_observability(application, settings)

    application.add_middleware(ErrorHandlingMiddleware)
    if _request_id_middleware_cls is not None:
        application.add_middleware(_request_id_middleware_cls)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get("/health", tags=["health"], summary="Health check")
    async def health_check() -> dict[str, str | int]:
        """Return service health metadata and Nifty 50 coverage count."""
        return {
            "status": "healthy",
            "service": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "environment": settings.ENVIRONMENT,
            "nifty50_stocks": len(settings.NIFTY50_SYMBOLS),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    application.include_router(api_router)
    _instrument_app(application)
    return application


app = create_app()
