from datetime import datetime
from typing import Callable

import httpx
from redress import Classification, ErrorClass

from rrlab.dispatcher_api import repo as dispatcher_repo
from rrlab.dispatcher_api.models import Destination, Event
from rrlab.worker import deliver
from rrlab.worker.classify import classify_exception, classify_result
from rrlab.worker.leasing import AttemptState, utcnow

DeliverFn = Callable[[Event, Destination, int, float], httpx.Response]


def run_delivery_attempt(
    session,
    event: Event,
    destination: Destination,
    attempt_state: AttemptState,
    *,
    timeout_s: float,
    deliver_fn: DeliverFn | None = None,
) -> httpx.Response:
    deliverer = deliver_fn or _default_deliver

    attempt_state.attempt_count += 1
    started_at = utcnow()
    attempt_state.last_attempt_at = started_at
    record = dispatcher_repo.create_attempt_start(
        session,
        event_id=event.id,
        attempt=attempt_state.attempt_count,
        started_at=started_at,
    )
    attempt_state.attempt_id = record.id

    try:
        response = deliverer(event, destination, attempt_state.attempt_count, timeout_s)
    except Exception as exc:  # noqa: BLE001 - re-raised for policy handling
        ended_at = utcnow()
        duration_ms = _duration_ms(started_at, ended_at)
        error_class = _classification_name(classify_exception(exc))
        dispatcher_repo.finish_attempt(
            session,
            attempt_id=record.id,
            ended_at=ended_at,
            duration_ms=duration_ms,
            error_class=error_class,
            cause="exception",
            http_status=None,
            exception_type=type(exc).__name__,
            summary=type(exc).__name__,
        )
        raise

    ended_at = utcnow()
    duration_ms = _duration_ms(started_at, ended_at)
    classification = classify_result(response)
    error_class = _classification_name(classification)
    cause = "result" if classification is not None else None
    summary = f"status={response.status_code}" if classification is not None else None
    dispatcher_repo.finish_attempt(
        session,
        attempt_id=record.id,
        ended_at=ended_at,
        duration_ms=duration_ms,
        error_class=error_class,
        cause=cause,
        http_status=response.status_code,
        exception_type=None,
        summary=summary,
    )
    return response


def _default_deliver(
    event: Event, destination: Destination, attempt_number: int, timeout_s: float
) -> httpx.Response:
    return deliver.deliver_event(
        event,
        destination,
        attempt_number=attempt_number,
        timeout_s=timeout_s,
    )


def _duration_ms(started_at: datetime, ended_at: datetime) -> int:
    return int((ended_at - started_at).total_seconds() * 1000)


def _classification_name(
    classification: ErrorClass | Classification | None,
) -> str | None:
    if classification is None:
        return None
    if isinstance(classification, Classification):
        return classification.klass.name
    return classification.name
