import logging
import time
from typing import Any

from fastapi import FastAPI, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Histogram,
    generate_latest,
    start_http_server,
)
from redress import EventName
from redress.policy import LogHook, MetricHook

REQUEST_COUNT = Counter(
    "rrlab_http_requests_total",
    "HTTP requests by service, method, path template, and status code.",
    ["service", "method", "path_template", "status_code"],
)

REQUEST_DURATION = Histogram(
    "rrlab_http_request_duration_seconds",
    "HTTP request duration in seconds by service, method, and path template.",
    ["service", "method", "path_template"],
)

REDRESS_EVENTS = Counter(
    "rrlab_redress_events_total",
    "Redress events by service, operation, event, class, stop reason, cause, and state.",
    ["service", "operation", "event", "class", "stop_reason", "cause", "state"],
)

REDRESS_SLEEP = Histogram(
    "rrlab_redress_sleep_seconds",
    "Redress sleep durations in seconds by service, operation, and class.",
    ["service", "operation", "class"],
)


def mount_metrics(app: FastAPI, service_name: str) -> None:
    @app.get("/metrics")
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.middleware("http")
    async def record_metrics(request: Request, call_next):
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            path_template = getattr(route, "path", "unknown")
            duration = time.perf_counter() - start

            REQUEST_COUNT.labels(
                service=service_name,
                method=request.method,
                path_template=path_template,
                status_code=str(status_code),
            ).inc()
            REQUEST_DURATION.labels(
                service=service_name,
                method=request.method,
                path_template=path_template,
            ).observe(duration)


def start_metrics_server(port: int) -> None:
    start_http_server(port)


def make_redress_metric_hook(service: str) -> MetricHook:
    def hook(event: str, attempt: int, sleep_s: float, tags: dict[str, Any]) -> None:
        del attempt
        operation = _normalize_tag(tags.get("operation"))
        klass = _normalize_tag(tags.get("class"))
        stop_reason = _normalize_tag(tags.get("stop_reason"))
        cause = _normalize_tag(tags.get("cause"))
        state = _normalize_tag(tags.get("state"))
        event_value = _normalize_tag(event)

        REDRESS_EVENTS.labels(
            **{
                "service": service,
                "operation": operation,
                "event": event_value,
                "class": klass,
                "stop_reason": stop_reason,
                "cause": cause,
                "state": state,
            }
        ).inc()

        if event_value in {EventName.RETRY.value, EventName.SCHEDULED.value} and sleep_s > 0:
            REDRESS_SLEEP.labels(
                **{
                    "service": service,
                    "operation": operation,
                    "class": klass,
                }
            ).observe(sleep_s)

    return hook


def make_redress_log_hook(service: str) -> LogHook:
    logger = logging.getLogger("rrlab.redress")

    def hook(event: str, fields: dict[str, Any]) -> None:
        logger.info(
            "redress event",
            extra={"event": event, "service": service, **_normalize_fields(fields)},
        )

    return hook


def _normalize_tag(value: Any) -> str:
    if value is None:
        return "none"
    text = str(value).strip()
    if not text:
        return "none"
    return text.lower()


def _normalize_fields(fields: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for key, value in fields.items():
        if isinstance(value, str):
            normalized[key] = value
        elif value is None:
            normalized[key] = None
        else:
            normalized[key] = value
    return normalized
