from datetime import datetime, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from rrlab.dispatcher_api.models import Destination, Event

STATUS_PENDING = "PENDING"
STATUS_SCHEDULED = "SCHEDULED"
STATUS_DELIVERING = "DELIVERING"
STATUS_DELIVERED = "DELIVERED"
STATUS_FAILED = "FAILED"
DUE_STATUSES = (STATUS_PENDING, STATUS_SCHEDULED)


def lease_expiry(now: datetime, lease_seconds: int) -> datetime:
    return now + timedelta(seconds=lease_seconds)


def claim_due_events(
    session: Session,
    *,
    now: datetime,
    batch_size: int,
    worker_id: str,
    lease_seconds: int,
) -> list[Event]:
    reclaimable_status = or_(
        Event.status.in_(DUE_STATUSES),
        and_(
            Event.status == STATUS_DELIVERING,
            or_(Event.lease_expires_at.is_(None), Event.lease_expires_at <= now),
        ),
    )
    due_filter = and_(
        reclaimable_status,
        or_(Event.next_attempt_at.is_(None), Event.next_attempt_at <= now),
        Event.available_at <= now,
        or_(Event.lease_expires_at.is_(None), Event.lease_expires_at <= now),
    )
    query = (
        select(Event)
        .where(due_filter)
        .order_by(Event.created_at)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    events = list(session.execute(query).scalars())
    if not events:
        return []

    expires_at = lease_expiry(now, lease_seconds)
    for event in events:
        event.status = STATUS_DELIVERING
        event.lease_owner = worker_id
        event.lease_expires_at = expires_at
    session.flush()
    return events


def get_destination(session: Session, destination_id) -> Destination | None:
    return session.get(Destination, destination_id)


def mark_scheduled(
    session: Session,
    event: Event,
    *,
    attempt_count: int,
    last_attempt_at: datetime,
    next_attempt_at: datetime,
    last_error_class: str | None,
    last_error_summary: str | None,
) -> None:
    event.status = STATUS_SCHEDULED
    event.attempt_count = attempt_count
    event.last_attempt_at = last_attempt_at
    event.next_attempt_at = next_attempt_at
    event.last_error_class = last_error_class
    event.last_error_summary = last_error_summary
    event.terminal_stop_reason = None
    _clear_lease(event)
    session.flush()


def mark_delivered(
    session: Session,
    event: Event,
    *,
    attempt_count: int,
    last_attempt_at: datetime,
) -> None:
    event.status = STATUS_DELIVERED
    event.attempt_count = attempt_count
    event.last_attempt_at = last_attempt_at
    event.next_attempt_at = None
    event.last_error_class = None
    event.last_error_summary = None
    event.terminal_stop_reason = None
    _clear_lease(event)
    session.flush()


def mark_failed(
    session: Session,
    event: Event,
    *,
    attempt_count: int,
    last_attempt_at: datetime,
    terminal_stop_reason: str | None,
    last_error_class: str | None,
    last_error_summary: str | None,
) -> None:
    event.status = STATUS_FAILED
    event.attempt_count = attempt_count
    event.last_attempt_at = last_attempt_at
    event.next_attempt_at = None
    event.last_error_class = last_error_class
    event.last_error_summary = last_error_summary
    event.terminal_stop_reason = terminal_stop_reason
    _clear_lease(event)
    session.flush()


def mark_aborted(session: Session, event: Event) -> None:
    event.status = STATUS_PENDING
    _clear_lease(event)
    session.flush()


def release_lease(session: Session, event: Event) -> None:
    _clear_lease(event)
    session.flush()


def _clear_lease(event: Event) -> None:
    event.lease_owner = None
    event.lease_expires_at = None
