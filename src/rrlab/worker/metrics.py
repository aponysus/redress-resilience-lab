from datetime import datetime, timedelta

from prometheus_client import Counter, Gauge, Histogram
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from rrlab.dispatcher_api.models import Event
from rrlab.worker import repo

QUEUE_DEPTH = Gauge(
    "rrlab_queue_depth",
    "Queue depth by status.",
    ["status"],
)

QUEUE_DUE_TOTAL = Gauge(
    "rrlab_queue_due_total",
    "Events due for delivery.",
)

QUEUE_SCHEDULED_TOTAL = Gauge(
    "rrlab_queue_scheduled_total",
    "Scheduled events waiting on next_attempt_at.",
)

DELIVERY_TERMINAL_TOTAL = Counter(
    "rrlab_delivery_terminal_total",
    "Terminal delivery outcomes by status.",
    ["status"],
)

DELIVERY_LATENCY = Histogram(
    "rrlab_delivery_latency_seconds",
    "Delivery latency in seconds.",
    buckets=(0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120, 300),
)

LEASES_STUCK_TOTAL = Gauge(
    "rrlab_leases_stuck_total",
    "Delivering events with expired leases.",
)

LEASES_EXPIRING_SOON_TOTAL = Gauge(
    "rrlab_leases_expiring_soon_total",
    "Delivering events with leases expiring soon.",
)

LEASE_EXPIRING_SOON_S = 5.0

QUEUE_STATUSES = (
    repo.STATUS_PENDING,
    repo.STATUS_SCHEDULED,
    repo.STATUS_DELIVERING,
    repo.STATUS_DELIVERED,
    repo.STATUS_FAILED,
)


def update_queue_metrics(
    session: Session, now: datetime, *, lease_warning_s: float = LEASE_EXPIRING_SOON_S
) -> None:
    status_counts = dict(
        session.execute(select(Event.status, func.count()).group_by(Event.status)).all()
    )
    for status in QUEUE_STATUSES:
        count = status_counts.get(status, 0)
        QUEUE_DEPTH.labels(status=status).set(float(count))

    due_count = session.execute(
        select(func.count())
        .select_from(Event)
        .where(
            Event.status.in_(repo.DUE_STATUSES),
            or_(Event.next_attempt_at.is_(None), Event.next_attempt_at <= now),
            Event.available_at <= now,
            or_(Event.lease_expires_at.is_(None), Event.lease_expires_at <= now),
        )
    ).scalar_one()
    QUEUE_DUE_TOTAL.set(float(due_count))

    scheduled_count = session.execute(
        select(func.count())
        .select_from(Event)
        .where(
            Event.status == repo.STATUS_SCHEDULED,
            Event.next_attempt_at.is_not(None),
            Event.next_attempt_at > now,
        )
    ).scalar_one()
    QUEUE_SCHEDULED_TOTAL.set(float(scheduled_count))

    expiring_cutoff = now + timedelta(seconds=lease_warning_s)
    stuck_count = session.execute(
        select(func.count())
        .select_from(Event)
        .where(
            Event.status == repo.STATUS_DELIVERING,
            Event.lease_expires_at.is_not(None),
            Event.lease_expires_at <= now,
        )
    ).scalar_one()
    LEASES_STUCK_TOTAL.set(float(stuck_count))

    expiring_count = session.execute(
        select(func.count())
        .select_from(Event)
        .where(
            Event.status == repo.STATUS_DELIVERING,
            Event.lease_expires_at.is_not(None),
            Event.lease_expires_at > now,
            Event.lease_expires_at <= expiring_cutoff,
        )
    ).scalar_one()
    LEASES_EXPIRING_SOON_TOTAL.set(float(expiring_count))


def record_delivery_terminal(status: str, latency_s: float) -> None:
    DELIVERY_TERMINAL_TOTAL.labels(status=status).inc()
    if latency_s >= 0:
        DELIVERY_LATENCY.observe(latency_s)
