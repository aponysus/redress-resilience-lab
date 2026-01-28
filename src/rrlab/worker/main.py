import logging
import os
import signal
import socket
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
from opentelemetry import trace
from redress import CircuitOpenError, EventName, StopReason

from rrlab.common.config import load_settings
from rrlab.common.logging import configure_logging
from rrlab.common.metrics import (
    make_redress_log_hook,
    make_redress_metric_hook,
    record_downstream_call,
    start_metrics_server,
    wrap_redress_log_hook,
    wrap_redress_metric_hook,
)
from rrlab.common.tracing import (
    build_service_name,
    configure_tracing,
    instrument_httpx,
)
from rrlab.dispatcher_api import repo as dispatcher_repo
from rrlab.dispatcher_api.db import db_session
from rrlab.dispatcher_api.models import Event
from rrlab.worker import attempts as worker_attempts
from rrlab.worker import leasing, repo
from rrlab.worker import metrics as worker_metrics
from rrlab.worker import policy as worker_policy

logger = logging.getLogger(__name__)

SERVICE_NAME = "worker"
OPERATION_NAME = "worker.deliver"
METRICS_PORT = 9100
MAX_ERROR_SUMMARY_CHARS = 200
_STOP = threading.Event()


def _handle_signal(signum: int, _frame: object | None) -> None:
    logger.info("worker shutdown signal received", extra={"signal": signum})
    _STOP.set()


def _build_worker_id() -> str:
    hostname = socket.gethostname()
    return f"{hostname}-{os.getpid()}"


def main() -> None:
    settings = load_settings()
    configure_logging(SERVICE_NAME, settings.log_level)
    configure_tracing(
        build_service_name(settings.service_name_prefix, SERVICE_NAME),
        settings.otel_exporter_otlp_endpoint,
        settings.otel_exporter_otlp_insecure,
    )
    instrument_httpx()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    start_metrics_server(METRICS_PORT)
    logger.info("metrics server started", extra={"port": METRICS_PORT})

    policy = worker_policy.build_policy(settings)
    worker_id = _build_worker_id()
    base_metric_hook = make_redress_metric_hook(SERVICE_NAME)
    base_log_hook = make_redress_log_hook(SERVICE_NAME)

    logger.info("worker started", extra={"worker_id": worker_id})
    while not _STOP.is_set():
        now = leasing.utcnow()
        with db_session() as session:
            events = repo.claim_due_events(
                session,
                now=now,
                batch_size=settings.worker_batch_size,
                worker_id=worker_id,
                lease_seconds=settings.worker_lease_seconds,
            )
            worker_metrics.update_queue_metrics(session, now)
            event_ids = [event.id for event in events]

        if not event_ids:
            time.sleep(settings.worker_poll_interval_s)
            continue

        for event_id in event_ids:
            try:
                _process_event(
                    event_id,
                    worker_id,
                    settings,
                    policy,
                    base_metric_hook,
                    base_log_hook,
                )
            except Exception:
                logger.exception(
                    "worker failed to process event",
                    extra={"event_id": str(event_id)},
                )

    logger.info("worker stopped")


def _process_event(
    event_id,
    worker_id: str,
    settings,
    policy,
    base_metric_hook,
    base_log_hook,
) -> None:
    with db_session() as session:
        event = session.get(Event, event_id)
        if event is None:
            logger.warning("event missing", extra={"event_id": str(event_id)})
            return

        now = leasing.utcnow()
        if not leasing.lease_valid(event, worker_id, now):
            logger.info(
                "lease not owned or expired",
                extra={"event_id": str(event.id), "lease_owner": event.lease_owner},
            )
            return

        destination = repo.get_destination(session, event.destination_id)
        if destination is None:
            _mark_missing_destination(session, event)
            logger.error(
                "destination missing",
                extra={"event_id": str(event.id), "destination_id": str(event.destination_id)},
            )
            return

        scenario = _extract_scenario(event.payload)
        run_id = _extract_run_id(event.payload)
        mode = _worker_mode(settings.worker_sleep_mode)
        _set_span_attributes(scenario=scenario, mode=mode, event_id=str(event.id), run_id=run_id)

        metric_hook = wrap_redress_metric_hook(
            base_metric_hook,
            {"scenario": scenario, "mode": mode, "run_id": run_id},
        )
        log_hook = wrap_redress_log_hook(
            base_log_hook,
            {"scenario": scenario, "mode": mode, "run_id": run_id, "event_id": str(event.id)},
        )

        attempt_state = leasing.AttemptState(attempt_count=event.attempt_count)
        attempt_in_flight = False

        def on_attempt_start(_ctx) -> None:
            nonlocal attempt_in_flight
            attempt_in_flight = True

        def on_attempt_end(_ctx) -> None:
            nonlocal attempt_in_flight
            attempt_in_flight = False

        def abort_if() -> bool:
            return _STOP.is_set() and not attempt_in_flight

        def attempt() -> httpx.Response:
            try:
                response = worker_attempts.run_delivery_attempt(
                    session,
                    event,
                    destination,
                    attempt_state,
                    timeout_s=settings.worker_request_timeout_s,
                )
            except Exception:  # noqa: BLE001 - re-raised for policy handling
                record_downstream_call(SERVICE_NAME, scenario, mode, run_id, "exception")
                raise
            record_downstream_call(SERVICE_NAME, scenario, mode, run_id, response.status_code)
            return response

        sleep_handler = None
        if settings.worker_sleep_mode == "defer":
            sleep_handler = leasing.build_defer_sleep_handler(
                session=session,
                event=event,
                attempt_state=attempt_state,
            )
        elif settings.worker_sleep_mode != "inline":
            logger.warning(
                "unknown worker sleep mode; defaulting to defer",
                extra={"sleep_mode": settings.worker_sleep_mode},
            )
            sleep_handler = leasing.build_defer_sleep_handler(
                session=session,
                event=event,
                attempt_state=attempt_state,
            )

        try:
            outcome = policy.execute(
                attempt,
                on_metric=metric_hook,
                on_log=log_hook,
                operation=OPERATION_NAME,
                abort_if=abort_if,
                sleep=sleep_handler,
                on_attempt_start=on_attempt_start,
                on_attempt_end=on_attempt_end,
            )
        except CircuitOpenError:
            _handle_circuit_open(session, event, attempt_state, settings)
            return

        _apply_outcome(session, event, outcome, attempt_state)


def _apply_outcome(session, event: Event, outcome, attempt_state: leasing.AttemptState) -> None:
    now = leasing.utcnow()
    _record_stop_reason(session, attempt_state, outcome)
    if outcome.ok:
        last_attempt_at = attempt_state.last_attempt_at or now
        repo.mark_delivered(
            session,
            event,
            attempt_count=attempt_state.attempt_count,
            last_attempt_at=last_attempt_at,
        )
        worker_metrics.record_delivery_terminal("delivered", _delivery_latency_seconds(event, now))
        logger.info(
            "event delivered",
            extra={"event_id": str(event.id), "attempt": attempt_state.attempt_count},
        )
        return

    if outcome.stop_reason is StopReason.SCHEDULED:
        logger.info(
            "event scheduled",
            extra={"event_id": str(event.id), "attempt": attempt_state.attempt_count},
        )
        return

    if outcome.stop_reason is StopReason.ABORTED:
        repo.mark_aborted(session, event)
        logger.info("event aborted", extra={"event_id": str(event.id)})
        return

    last_attempt_at = attempt_state.last_attempt_at or event.last_attempt_at or now
    last_error_class = outcome.last_class.name if outcome.last_class else None
    last_error_summary = _summarize_failure(outcome)
    terminal_stop_reason = outcome.stop_reason.value if outcome.stop_reason else None
    repo.mark_failed(
        session,
        event,
        attempt_count=attempt_state.attempt_count,
        last_attempt_at=last_attempt_at,
        terminal_stop_reason=terminal_stop_reason,
        last_error_class=last_error_class,
        last_error_summary=last_error_summary,
    )
    worker_metrics.record_delivery_terminal("failed", _delivery_latency_seconds(event, now))
    logger.warning(
        "event failed",
        extra={
            "event_id": str(event.id),
            "attempt": attempt_state.attempt_count,
            "stop_reason": terminal_stop_reason,
        },
    )


def _record_stop_reason(session, attempt_state: leasing.AttemptState, outcome) -> None:
    if attempt_state.attempt_id is None:
        return
    if outcome.stop_reason is None:
        return
    dispatcher_repo.update_attempt_stop_reason(
        session,
        attempt_id=attempt_state.attempt_id,
        stop_reason=outcome.stop_reason.value,
    )


def _handle_circuit_open(
    session,
    event: Event,
    attempt_state: leasing.AttemptState,
    settings,
) -> None:
    now = leasing.utcnow()
    next_attempt_at = now + timedelta(seconds=settings.breaker_recovery_timeout_s)
    last_attempt_at = event.last_attempt_at or now
    repo.mark_scheduled(
        session,
        event,
        attempt_count=attempt_state.attempt_count,
        last_attempt_at=last_attempt_at,
        next_attempt_at=next_attempt_at,
        last_error_class=event.last_error_class,
        last_error_summary="circuit_open",
    )
    dispatcher_repo.update_last_attempt_summary(
        session,
        event_id=event.id,
        summary="circuit_open",
        redress_event=EventName.CIRCUIT_REJECTED.value,
    )
    logger.info(
        "event scheduled due to circuit open",
        extra={
            "event_id": str(event.id),
            "attempt": attempt_state.attempt_count,
            "next_attempt_at": next_attempt_at.isoformat(),
        },
    )


def _mark_missing_destination(session, event: Event) -> None:
    now = leasing.utcnow()
    last_attempt_at = event.last_attempt_at or now
    repo.mark_failed(
        session,
        event,
        attempt_count=event.attempt_count,
        last_attempt_at=last_attempt_at,
        terminal_stop_reason=None,
        last_error_class=None,
        last_error_summary="destination not found",
    )
    worker_metrics.record_delivery_terminal("failed", _delivery_latency_seconds(event, now))


def _summarize_failure(outcome) -> str | None:
    summary: str | None = None
    if outcome.last_exception is not None:
        summary = type(outcome.last_exception).__name__
    elif outcome.last_result is not None:
        result = outcome.last_result
        if isinstance(result, httpx.Response):
            summary = f"status={result.status_code}"
        else:
            summary = type(result).__name__

    if summary is None:
        return None
    if len(summary) > MAX_ERROR_SUMMARY_CHARS:
        summary = f"{summary[:MAX_ERROR_SUMMARY_CHARS]}..."
    return summary


def _delivery_latency_seconds(event: Event, now: datetime) -> float:
    created_at = event.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    latency = (now - created_at).total_seconds()
    return max(latency, 0.0)


def _extract_scenario(payload) -> str:
    if isinstance(payload, dict):
        value = payload.get("demo")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "manual"


def _extract_run_id(payload) -> str | None:
    if isinstance(payload, dict):
        value = payload.get("run_id")
        if isinstance(value, str):
            text = value.strip()
            if text:
                return text
    return None


def _worker_mode(sleep_mode: str) -> str:
    return "naive" if sleep_mode == "inline" else "redress"


def _set_span_attributes(*, scenario: str, mode: str, event_id: str, run_id: str | None) -> None:
    span = trace.get_current_span()
    if span is None or not span.is_recording():
        return
    span.set_attribute("rrlab.scenario", scenario)
    span.set_attribute("rrlab.mode", mode)
    span.set_attribute("rrlab.event_id", event_id)
    if run_id:
        span.set_attribute("rrlab.run_id", run_id)


if __name__ == "__main__":
    main()
