"""Observability setup: OpenTelemetry tracing, custom metrics, Cloud Logging, and request ID tracking."""

from __future__ import annotations

import contextvars
import json
import logging
import os
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    ConsoleMetricExporter,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
)

try:
    from .. import config as _app_config
except (ImportError, ValueError):
    try:
        from app import config as _app_config  # type: ignore[no-redef]
    except ImportError:
        _app_config = None

try:
    from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter
except ImportError:  # pragma: no cover - optional GCP exporter
    CloudTraceSpanExporter = None  # type: ignore[assignment, misc]

try:
    from opentelemetry.exporter.cloud_monitoring import CloudMonitoringMetricsExporter
except ImportError:  # pragma: no cover - optional GCP exporter
    CloudMonitoringMetricsExporter = None  # type: ignore[assignment, misc]

try:
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
        OTLPSpanExporter,
    )
except ImportError:  # pragma: no cover - optional OTLP exporter
    OTLPSpanExporter = None  # type: ignore[assignment, misc]

try:
    import google.cloud.logging as gcp_logging
    from google.cloud.logging.handlers import CloudLoggingHandler
except ImportError:  # pragma: no cover - optional GCP logging
    gcp_logging = None  # type: ignore[assignment]
    CloudLoggingHandler = None  # type: ignore[assignment, misc]


_request_id_var: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "request_id", default=None
)

_STANDARD_RECORD_ATTRS = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "message",
        "asctime",
        "taskName",
    }
)


@dataclass
class ObservabilityMetrics:
    """Collection of custom OpenTelemetry metrics for the trading application."""

    api_requests: Any
    api_latency_ms: Any
    bigquery_queries: Any
    bigquery_duration_ms: Any
    ingestion_runs: Any
    ingestion_stocks_processed: Any
    ml_forecasts: Any
    sentiment_analyses: Any
    cache_operations: Any


_service_name: str = "indian-stock-trading-app"
_project_id: Optional[str] = None
_observability_initialized: bool = False
_metrics_bundle: Optional[ObservabilityMetrics] = None


def _resolve_config_value(*names: str, default: Optional[str] = None) -> Optional[str]:
    """Read a string configuration setting from config module, settings, or env."""
    if _app_config is not None:
        settings_obj = getattr(_app_config, "settings", None)
        for name in names:
            if settings_obj is not None:
                val = getattr(settings_obj, name, None)
                if val:
                    return str(val)
            val = getattr(_app_config, name, None)
            if val:
                return str(val)
    for name in names:
        env_val = os.getenv(name)
        if env_val:
            return env_val
    return default


def get_request_id() -> Optional[str]:
    """Return the active request ID for the current async/thread context."""
    return _request_id_var.get()


def set_request_id(request_id: Optional[str] = None) -> contextvars.Token[Optional[str]]:
    """Bind a request ID (generating one if omitted) to the current context."""
    resolved = request_id or uuid.uuid4().hex
    return _request_id_var.set(resolved)


def reset_request_id(token: contextvars.Token[Optional[str]]) -> None:
    """Restore the previous request ID context using the token from ``set_request_id``."""
    _request_id_var.reset(token)


class JsonLogFormatter(logging.Formatter):
    """Structured JSON formatter compatible with Google Cloud Logging and local stdout."""

    def __init__(self, service_name: str, project_id: Optional[str] = None) -> None:
        super().__init__()
        self.service_name = service_name
        self.project_id = project_id

    def format(self, record: logging.LogRecord) -> str:
        """Serialize a log record into a single-line JSON string."""
        timestamp = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        payload: dict[str, Any] = {
            "timestamp": timestamp,
            "severity": record.levelname,
            "level": record.levelname,
            "service": self.service_name,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }

        request_id = get_request_id()
        if request_id:
            payload["request_id"] = request_id

        span = trace.get_current_span()
        span_ctx = span.get_span_context() if span is not None else None
        if span_ctx is not None and span_ctx.is_valid:
            trace_id_hex = format(span_ctx.trace_id, "032x")
            span_id_hex = format(span_ctx.span_id, "016x")
            payload["trace_id"] = trace_id_hex
            payload["span_id"] = span_id_hex
            payload["logging.googleapis.com/spanId"] = span_id_hex
            payload["logging.googleapis.com/trace_sampled"] = bool(
                span_ctx.trace_flags.sampled
            )
            if self.project_id:
                payload["logging.googleapis.com/trace"] = (
                    f"projects/{self.project_id}/traces/{trace_id_hex}"
                )

        extra_fields = {
            key: value
            for key, value in record.__dict__.items()
            if key not in _STANDARD_RECORD_ATTRS and not key.startswith("_")
        }
        if extra_fields:
            payload["extra"] = extra_fields

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str, ensure_ascii=False)


def _create_metrics_bundle(service_name: str) -> ObservabilityMetrics:
    """Create and register the application's custom OpenTelemetry instruments."""
    meter = metrics.get_meter(service_name)
    return ObservabilityMetrics(
        api_requests=meter.create_counter(
            name="trading_app.api.requests",
            unit="1",
            description="Total HTTP API requests handled",
        ),
        api_latency_ms=meter.create_histogram(
            name="trading_app.api.latency_ms",
            unit="ms",
            description="HTTP API request duration in milliseconds",
        ),
        bigquery_queries=meter.create_counter(
            name="trading_app.bigquery.queries",
            unit="1",
            description="Total BigQuery SQL and ML queries executed",
        ),
        bigquery_duration_ms=meter.create_histogram(
            name="trading_app.bigquery.duration_ms",
            unit="ms",
            description="BigQuery operation latency in milliseconds",
        ),
        ingestion_runs=meter.create_counter(
            name="trading_app.ingestion.runs",
            unit="1",
            description="Total data ingestion pipeline runs",
        ),
        ingestion_stocks_processed=meter.create_counter(
            name="trading_app.ingestion.stocks_processed",
            unit="1",
            description="Number of stocks processed by data ingestion",
        ),
        ml_forecasts=meter.create_counter(
            name="trading_app.ml.forecasts",
            unit="1",
            description="BigQuery ML forecasts generated",
        ),
        sentiment_analyses=meter.create_counter(
            name="trading_app.sentiment.analyses",
            unit="1",
            description="Stock and market sentiment analyses performed",
        ),
        cache_operations=meter.create_counter(
            name="trading_app.cache.operations",
            unit="1",
            description="Cache operation counts labeled by outcome",
        ),
    )


def setup_observability(
    service_name: str = "indian-stock-trading-app",
    project_id: Optional[str] = None,
    log_level: Optional[str] = None,
    enable_cloud_trace: bool = True,
    enable_cloud_logging: bool = True,
    enable_console_exporter: bool = False,
    force: bool = False,
) -> ObservabilityMetrics:
    """Initialize OpenTelemetry tracing, metrics, and Cloud/JSON structured logging.

    Args:
        service_name: Logical service name reported to Cloud Trace, Monitoring, and logs.
        project_id: Optional GCP project ID override.
        log_level: Optional log level string (e.g. ``"INFO"``, ``"DEBUG"``).
        enable_cloud_trace: Attempt to attach Google Cloud Trace span exporter.
        enable_cloud_logging: Attempt to attach Google Cloud Logging handler.
        enable_console_exporter: Emit spans/metrics to stdout for local debugging.
        force: Re-initialize providers even if already configured.

    Returns:
        Configured ``ObservabilityMetrics`` container.
    """
    global _service_name, _project_id, _observability_initialized, _metrics_bundle

    if _observability_initialized and not force and _metrics_bundle is not None:
        return _metrics_bundle

    _service_name = service_name
    _project_id = project_id or _resolve_config_value(
        "GCP_PROJECT_ID", "gcp_project_id", "GOOGLE_CLOUD_PROJECT", "PROJECT_ID"
    )

    resolved_level_name = (
        log_level or _resolve_config_value("LOG_LEVEL", "log_level", default="INFO") or "INFO"
    ).upper()
    resolved_level = getattr(logging, resolved_level_name, logging.INFO)

    # 1. Configure structured root logging and optional Cloud Logging handler
    root_logger = logging.getLogger()
    root_logger.setLevel(resolved_level)

    for handler in list(root_logger.handlers):
        if getattr(handler, "_trading_app_managed", False):
            root_logger.removeHandler(handler)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setLevel(resolved_level)
    stream_handler.setFormatter(JsonLogFormatter(service_name=service_name, project_id=_project_id))
    setattr(stream_handler, "_trading_app_managed", True)
    root_logger.addHandler(stream_handler)

    obs_logger = logging.getLogger(__name__)

    if enable_cloud_logging and gcp_logging is not None and CloudLoggingHandler is not None:
        try:
            import re as _re

            safe_log_name = _re.sub(r"[^a-zA-Z0-9._-]", "-", service_name).strip("-") or "niftyai-backend"
            client = gcp_logging.Client(project=_project_id)
            cloud_handler = CloudLoggingHandler(client, name=safe_log_name)
            cloud_handler.setLevel(resolved_level)
            setattr(cloud_handler, "_trading_app_managed", True)
            root_logger.addHandler(cloud_handler)
            obs_logger.info("Google Cloud Logging handler enabled for service=%s", service_name)
        except Exception as exc:
            obs_logger.warning(
                "Cloud Logging unavailable, using structured JSON stdout logging: %s",
                exc,
            )

    # 2. Configure OpenTelemetry TracerProvider + exporter
    resource = Resource.create(
        {
            "service.name": service_name,
            "service.namespace": "indian-stock-trading-app",
            **({"cloud.account.id": _project_id} if _project_id else {}),
        }
    )
    tracer_provider = TracerProvider(resource=resource)

    trace_exporter_attached = False
    if enable_cloud_trace and CloudTraceSpanExporter is not None:
        try:
            cloud_trace_exporter = (
                CloudTraceSpanExporter(project_id=_project_id)
                if _project_id
                else CloudTraceSpanExporter()
            )
            tracer_provider.add_span_processor(BatchSpanProcessor(cloud_trace_exporter))
            trace_exporter_attached = True
            obs_logger.info("Google Cloud Trace exporter attached for service=%s", service_name)
        except Exception as exc:
            obs_logger.warning("Cloud Trace exporter initialization failed: %s", exc)

    otlp_endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not trace_exporter_attached and otlp_endpoint and OTLPSpanExporter is not None:
        try:
            tracer_provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=otlp_endpoint))
            )
            trace_exporter_attached = True
            obs_logger.info("OTLP trace exporter attached (%s)", otlp_endpoint)
        except Exception as exc:
            obs_logger.warning("OTLP trace exporter initialization failed: %s", exc)

    if not trace_exporter_attached and enable_console_exporter:
        tracer_provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))

    if type(trace.get_tracer_provider()).__name__ == "ProxyTracerProvider":
        trace.set_tracer_provider(tracer_provider)

    # 3. Configure OpenTelemetry MeterProvider + custom metrics
    metric_readers = []
    if _project_id and CloudMonitoringMetricsExporter is not None:
        try:
            monitoring_exporter = CloudMonitoringMetricsExporter(project_id=_project_id)
            metric_readers.append(
                PeriodicExportingMetricReader(monitoring_exporter, export_interval_millis=60000)
            )
            obs_logger.info("Cloud Monitoring metric exporter enabled")
        except Exception as exc:
            obs_logger.warning("Cloud Monitoring metric exporter unavailable: %s", exc)
    elif enable_console_exporter:
        metric_readers.append(
            PeriodicExportingMetricReader(ConsoleMetricExporter(), export_interval_millis=60000)
        )

    meter_provider = MeterProvider(resource=resource, metric_readers=metric_readers)
    metrics.set_meter_provider(meter_provider)

    _metrics_bundle = _create_metrics_bundle(service_name)
    _observability_initialized = True
    obs_logger.info("Observability initialized for service=%s", service_name)
    return _metrics_bundle


def get_tracer(name: Optional[str] = None) -> trace.Tracer:
    """Return the configured OpenTelemetry tracer."""
    return trace.get_tracer(name or _service_name)


def get_logger(name: str) -> logging.Logger:
    """Return a logger configured with structured JSON formatting."""
    target_logger = logging.getLogger(name)
    root_logger = logging.getLogger()
    if not root_logger.handlers and not target_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonLogFormatter(service_name=_service_name, project_id=_project_id))
        setattr(handler, "_trading_app_managed", True)
        root_logger.addHandler(handler)
        if root_logger.level == logging.NOTSET:
            root_logger.setLevel(logging.INFO)
    return target_logger


def get_metrics() -> ObservabilityMetrics:
    """Return initialized custom metrics, lazily creating defaults if needed."""
    global _metrics_bundle
    if _metrics_bundle is None:
        _metrics_bundle = _create_metrics_bundle(_service_name)
    return _metrics_bundle


class RequestIDMiddleware:
    """Pure ASGI middleware to propagate X-Request-ID, trace spans, and request metrics."""

    def __init__(self, app: Any, header_name: str = "X-Request-ID") -> None:
        self.app = app
        self.header_name = header_name
        self._header_bytes = header_name.lower().encode("latin-1")

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[[], Awaitable[dict[str, Any]]],
        send: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming_request_id: Optional[str] = None
        for key, value in scope.get("headers", []):
            if key.lower() == self._header_bytes:
                incoming_request_id = value.decode("latin-1").strip()
                break

        request_id = incoming_request_id or uuid.uuid4().hex
        token = set_request_id(request_id)
        start = time.perf_counter()
        method = scope.get("method", "UNKNOWN")
        path = scope.get("path", "/")
        status_code = 500
        tracer = get_tracer(__name__)
        app_metrics = get_metrics()

        async def send_with_request_id(message: dict[str, Any]) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 200))
                headers = list(message.get("headers", []))
                has_header = any(k.lower() == self._header_bytes for k, _ in headers)
                if not has_header:
                    headers.append((self._header_bytes, request_id.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            with tracer.start_as_current_span(f"{method} {path}") as span:
                span.set_attribute("http.request_id", request_id)
                span.set_attribute("http.method", method)
                span.set_attribute("http.target", path)
                await self.app(scope, receive, send_with_request_id)
                span.set_attribute("http.status_code", status_code)
        finally:
            duration_ms = (time.perf_counter() - start) * 1000.0
            attrs = {"method": method, "path": path, "status_code": str(status_code)}
            try:
                app_metrics.api_requests.add(1, attrs)
                app_metrics.api_latency_ms.record(duration_ms, attrs)
            except Exception:
                pass
            reset_request_id(token)


async def request_id_middleware(request: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
    """FastAPI/Starlette HTTP middleware function helper for request ID & latency tracking."""
    incoming = request.headers.get("X-Request-ID") or request.headers.get("x-request-id")
    request_id = incoming.strip() if incoming else uuid.uuid4().hex
    token = set_request_id(request_id)
    start = time.perf_counter()
    tracer = get_tracer(__name__)
    app_metrics = get_metrics()
    status_code = 500

    try:
        if hasattr(request, "state"):
            request.state.request_id = request_id
        with tracer.start_as_current_span(f"{request.method} {request.url.path}") as span:
            span.set_attribute("http.request_id", request_id)
            span.set_attribute("http.method", request.method)
            span.set_attribute("http.target", request.url.path)
            response = await call_next(request)
            status_code = getattr(response, "status_code", 200)
            span.set_attribute("http.status_code", status_code)
            response.headers["X-Request-ID"] = request_id
            return response
    finally:
        duration_ms = (time.perf_counter() - start) * 1000.0
        attrs = {
            "method": getattr(request, "method", "UNKNOWN"),
            "path": getattr(getattr(request, "url", None), "path", "/"),
            "status_code": str(status_code),
        }
        try:
            app_metrics.api_requests.add(1, attrs)
            app_metrics.api_latency_ms.record(duration_ms, attrs)
        except Exception:
            pass
        reset_request_id(token)
