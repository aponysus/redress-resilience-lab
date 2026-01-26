from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from rrlab.common.config import load_settings
from rrlab.dispatcher_api.models import Attempt, Destination, Event

DEFAULT_DESTINATION_NAME = "default"

_settings = load_settings()


def get_or_create_default_destination(session: Session) -> Destination:
    destination = session.execute(
        select(Destination).where(Destination.name == DEFAULT_DESTINATION_NAME)
    ).scalar_one_or_none()
    if destination is not None:
        return destination

    url = f"{_settings.downstream_base_url.rstrip('/')}/work"
    destination = Destination(name=DEFAULT_DESTINATION_NAME, url=url)
    session.add(destination)
    session.flush()
    return destination


def get_destination_by_name(session: Session, name: str) -> Destination | None:
    return session.execute(select(Destination).where(Destination.name == name)).scalar_one_or_none()


def list_destinations(session: Session) -> list[Destination]:
    return list(session.execute(select(Destination).order_by(Destination.name)).scalars())


def create_event(
    session: Session,
    *,
    destination: Destination,
    source: str,
    payload: dict[str, Any],
    headers: dict[str, str] | None,
) -> Event:
    event = Event(
        destination_id=destination.id,
        source=source,
        payload=payload,
        headers=headers or {},
        status="PENDING",
    )
    session.add(event)
    session.flush()
    return event


def get_event(session: Session, event_id: UUID) -> Event | None:
    return session.get(Event, event_id)


def create_destination(session: Session, *, name: str, url: str) -> Destination:
    destination = Destination(name=name, url=url)
    session.add(destination)
    session.flush()
    return destination


def create_attempt_start(
    session: Session,
    *,
    event_id: UUID,
    attempt: int,
    started_at,
) -> Attempt:
    record = Attempt(event_id=event_id, attempt=attempt, started_at=started_at)
    session.add(record)
    session.flush()
    return record


def finish_attempt(
    session: Session,
    *,
    attempt_id: UUID,
    ended_at,
    duration_ms: int | None,
    redress_event: str | None = None,
    error_class: str | None = None,
    stop_reason: str | None = None,
    cause: str | None = None,
    sleep_s: float | None = None,
    http_status: int | None = None,
    exception_type: str | None = None,
    summary: str | None = None,
) -> None:
    record = session.get(Attempt, attempt_id)
    if record is None:
        return
    record.ended_at = ended_at
    record.duration_ms = duration_ms
    record.redress_event = redress_event
    record.error_class = error_class
    record.stop_reason = stop_reason
    record.cause = cause
    record.sleep_s = sleep_s
    record.http_status = http_status
    record.exception_type = exception_type
    record.summary = summary
    session.flush()


def update_attempt_schedule(
    session: Session,
    *,
    attempt_id: UUID,
    sleep_s: float,
    redress_event: str | None,
    stop_reason: str | None,
) -> None:
    record = session.get(Attempt, attempt_id)
    if record is None:
        return
    record.sleep_s = sleep_s
    record.redress_event = redress_event
    record.stop_reason = stop_reason
    session.flush()


def update_attempt_stop_reason(
    session: Session,
    *,
    attempt_id: UUID,
    stop_reason: str | None,
) -> None:
    record = session.get(Attempt, attempt_id)
    if record is None:
        return
    record.stop_reason = stop_reason
    session.flush()


def update_last_attempt_summary(
    session: Session,
    *,
    event_id: UUID,
    summary: str,
    redress_event: str | None = None,
    stop_reason: str | None = None,
) -> None:
    record = session.execute(
        select(Attempt)
        .where(Attempt.event_id == event_id)
        .order_by(Attempt.attempt.desc())
        .limit(1)
    ).scalar_one_or_none()
    if record is None:
        return
    record.summary = summary
    if redress_event is not None:
        record.redress_event = redress_event
    if stop_reason is not None:
        record.stop_reason = stop_reason
    session.flush()


def list_attempts(session: Session, event_id: UUID) -> list[Attempt]:
    return list(
        session.execute(
            select(Attempt).where(Attempt.event_id == event_id).order_by(Attempt.attempt)
        ).scalars()
    )


def delete_attempts(session: Session, event_id: UUID) -> None:
    session.execute(delete(Attempt).where(Attempt.event_id == event_id))
    session.flush()


def requeue_event(session: Session, event: Event) -> Event:
    event.status = "PENDING"
    event.attempt_count = 0
    event.last_attempt_at = None
    event.next_attempt_at = None
    event.last_error_class = None
    event.last_error_summary = None
    event.terminal_stop_reason = None
    event.lease_owner = None
    event.lease_expires_at = None
    session.flush()
    return event
