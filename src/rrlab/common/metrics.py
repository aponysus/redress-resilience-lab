import logging
import re
import time
from typing import Any

from fastapi import FastAPI, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    start_http_server,
)
from redress import EventName
from redress.policy import LogHook, MetricHook

REQUEST_COUNT = Counter(
    "rrlab_http_requests_total",
    "HTTP requests by service, method, path template, and status code.",
    ["service", "method", "path_template", "status_code", "scenario", "mode", "run_id"],
)

REQUEST_DURATION = Histogram(
    "rrlab_http_request_duration_seconds",
    "HTTP request duration in seconds by service, method, and path template.",
    ["service", "method", "path_template", "scenario", "mode", "run_id"],
)

REDRESS_EVENTS = Counter(
    "rrlab_redress_events_total",
    "Redress events by service, operation, event, class, stop reason, cause, and state.",
    [
        "service",
        "operation",
        "event",
        "class",
        "stop_reason",
        "cause",
        "state",
        "scenario",
        "mode",
        "run_id",
    ],
)

REDRESS_SLEEP = Histogram(
    "rrlab_redress_sleep_seconds",
    "Redress sleep durations in seconds by service, operation, and class.",
    ["service", "operation", "class", "scenario", "mode", "run_id"],
)

DOWNSTREAM_CALLS = Counter(
    "rrlab_downstream_calls_total",
    "Downstream calls by service, scenario, mode, and status code.",
    ["service", "scenario", "mode", "run_id", "status_code"],
)

DEMO_RUNS = Counter(
    "rrlab_demo_run_total",
    "Demo runs by service, demo, and mode.",
    ["service", "demo", "mode", "run_id"],
)

DEMO_ACTIVE = Gauge(
    "rrlab_demo_active",
    "Demo run state (1 while demo is active).",
    ["service", "demo", "mode", "run_id"],
)

DEMO_PHASE = Gauge(
    "rrlab_demo_phase",
    "Demo phase (1 while phase is active).",
    ["service", "demo", "mode", "run_id", "phase"],
)

DEMO_SUMMARY_SUCCESS = Gauge(
    "rrlab_demo_summary_success",
    "Demo summary successes for the run.",
    ["service", "demo", "mode", "run_id"],
)

DEMO_SUMMARY_DOWNSTREAM_CALLS = Gauge(
    "rrlab_demo_summary_downstream_calls",
    "Demo summary downstream calls for the run.",
    ["service", "demo", "mode", "run_id"],
)

DEMO_SUMMARY_DOWNSTREAM_429 = Gauge(
    "rrlab_demo_summary_downstream_429",
    "Demo summary downstream 429s for the run.",
    ["service", "demo", "mode", "run_id"],
)

DEMO_SUMMARY_RETRIES = Gauge(
    "rrlab_demo_summary_retries",
    "Demo summary retry decisions for the run.",
    ["service", "demo", "mode", "run_id"],
)

DEMO_SUMMARY_CIRCUIT_REJECTS = Gauge(
    "rrlab_demo_summary_circuit_rejects",
    "Demo summary circuit rejects for the run.",
    ["service", "demo", "mode", "run_id"],
)

DEMO_SUMMARY_DURATION = Gauge(
    "rrlab_demo_summary_duration_seconds",
    "Demo summary duration in seconds for the run.",
    ["service", "demo", "mode", "run_id"],
)

SCENARIO_ALLOWLIST = {
    "retry-after",
    "defer",
    "defer-crashproof",
    "breaker",
    "abort",
    "timeline",
    "load",
    "manual",
    "unknown",
}

MODE_ALLOWLIST = {"redress", "naive", "compare", "manual", "unknown"}
RUN_ID_SANITIZE_RE = re.compile(r"[^a-z0-9_-]+")
MAX_RUN_ID_LEN = 64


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
            scenario = _normalize_scenario(getattr(request.state, "rrlab_scenario", None))
            mode = _normalize_mode(getattr(request.state, "rrlab_mode", None))
            run_id = _normalize_run_id(getattr(request.state, "rrlab_run_id", None))

            REQUEST_COUNT.labels(
                service=service_name,
                method=request.method,
                path_template=path_template,
                status_code=str(status_code),
                scenario=scenario,
                mode=mode,
                run_id=run_id,
            ).inc()
            REQUEST_DURATION.labels(
                service=service_name,
                method=request.method,
                path_template=path_template,
                scenario=scenario,
                mode=mode,
                run_id=run_id,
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
        scenario = _normalize_scenario(tags.get("scenario"))
        mode = _normalize_mode(tags.get("mode"))
        run_id = _normalize_run_id(tags.get("run_id"))

        REDRESS_EVENTS.labels(
            **{
                "service": service,
                "operation": operation,
                "event": event_value,
                "class": klass,
                "stop_reason": stop_reason,
                "cause": cause,
                "state": state,
                "scenario": scenario,
                "mode": mode,
                "run_id": run_id,
            }
        ).inc()

        if event_value in {EventName.RETRY.value, EventName.SCHEDULED.value} and sleep_s > 0:
            REDRESS_SLEEP.labels(
                **{
                    "service": service,
                    "operation": operation,
                    "class": klass,
                    "scenario": scenario,
                    "mode": mode,
                    "run_id": run_id,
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


def record_downstream_call(
    service: str,
    scenario: str | None,
    mode: str | None,
    run_id: str | None,
    status_code: str | int,
) -> None:
    scenario_value = _normalize_scenario(scenario)
    mode_value = _normalize_mode(mode)
    run_id_value = _normalize_run_id(run_id)
    DOWNSTREAM_CALLS.labels(
        service=service,
        scenario=scenario_value,
        mode=mode_value,
        run_id=run_id_value,
        status_code=str(status_code),
    ).inc()


def record_demo_run(service: str, demo: str | None, mode: str | None, run_id: str | None) -> None:
    demo_value = _normalize_scenario(demo)
    mode_value = _normalize_mode(mode)
    run_id_value = _normalize_run_id(run_id)
    DEMO_RUNS.labels(
        service=service,
        demo=demo_value,
        mode=mode_value,
        run_id=run_id_value,
    ).inc()


def record_demo_active(
    service: str, demo: str | None, mode: str | None, run_id: str | None, *, active: bool
) -> None:
    demo_value = _normalize_scenario(demo)
    mode_value = _normalize_mode(mode)
    run_id_value = _normalize_run_id(run_id)
    DEMO_ACTIVE.labels(
        service=service,
        demo=demo_value,
        mode=mode_value,
        run_id=run_id_value,
    ).set(1.0 if active else 0.0)


def record_demo_phase(
    service: str,
    demo: str | None,
    mode: str | None,
    run_id: str | None,
    phase: str,
    *,
    active: bool,
) -> None:
    demo_value = _normalize_scenario(demo)
    mode_value = _normalize_mode(mode)
    phase_value = _normalize_tag(phase)
    run_id_value = _normalize_run_id(run_id)
    DEMO_PHASE.labels(
        service=service,
        demo=demo_value,
        mode=mode_value,
        run_id=run_id_value,
        phase=phase_value,
    ).set(1.0 if active else 0.0)


def record_demo_summary(
    service: str,
    demo: str | None,
    mode: str | None,
    run_id: str | None,
    *,
    success_count: float,
    downstream_calls: float,
    downstream_429: float,
    retries: float,
    circuit_rejects: float,
    duration_s: float,
) -> None:
    demo_value = _normalize_scenario(demo)
    mode_value = _normalize_mode(mode)
    run_id_value = _normalize_run_id(run_id)
    labels = {
        "service": service,
        "demo": demo_value,
        "mode": mode_value,
        "run_id": run_id_value,
    }
    DEMO_SUMMARY_SUCCESS.labels(**labels).set(float(success_count))
    DEMO_SUMMARY_DOWNSTREAM_CALLS.labels(**labels).set(float(downstream_calls))
    DEMO_SUMMARY_DOWNSTREAM_429.labels(**labels).set(float(downstream_429))
    DEMO_SUMMARY_RETRIES.labels(**labels).set(float(retries))
    DEMO_SUMMARY_CIRCUIT_REJECTS.labels(**labels).set(float(circuit_rejects))
    DEMO_SUMMARY_DURATION.labels(**labels).set(max(float(duration_s), 0.0))


def _normalize_tag(value: Any) -> str:
    if value is None:
        return "none"
    text = str(value).strip()
    if not text:
        return "none"
    return text.lower()


def _normalize_scenario(value: Any) -> str:
    text = _normalize_tag(value)
    if text == "none":
        return "unknown"
    if text in SCENARIO_ALLOWLIST:
        return text
    return "other"


def _normalize_mode(value: Any) -> str:
    text = _normalize_tag(value)
    if text == "none":
        return "unknown"
    if text in MODE_ALLOWLIST:
        return text
    return "other"


def _normalize_run_id(value: Any) -> str:
    text = _normalize_tag(value)
    if text == "none":
        return "none"
    sanitized = RUN_ID_SANITIZE_RE.sub("-", text)
    if not sanitized:
        return "invalid"
    if len(sanitized) > MAX_RUN_ID_LEN:
        sanitized = sanitized[:MAX_RUN_ID_LEN]
    return sanitized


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


def wrap_redress_metric_hook(hook: MetricHook, extra_tags: dict[str, Any]) -> MetricHook:
    def wrapped(event: str, attempt: int, sleep_s: float, tags: dict[str, Any]) -> None:
        merged = dict(tags)
        merged.update(extra_tags)
        hook(event, attempt, sleep_s, merged)

    return wrapped


def wrap_redress_log_hook(hook: LogHook, extra_fields: dict[str, Any]) -> LogHook:
    def wrapped(event: str, fields: dict[str, Any]) -> None:
        merged = dict(fields)
        merged.update(extra_fields)
        hook(event, merged)

    return wrapped
