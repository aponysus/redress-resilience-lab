from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from redress import EventName, SleepDecision, StopReason
from redress.strategies import BackoffContext
from sqlalchemy.orm import Session

from rrlab.dispatcher_api import repo as dispatcher_repo
from rrlab.dispatcher_api.models import Event
from rrlab.worker import repo


@dataclass
class AttemptState:
    attempt_count: int
    last_attempt_at: datetime | None = None
    attempt_id: UUID | None = None


Clock = Callable[[], datetime]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def lease_valid(event: Event, worker_id: str, now: datetime) -> bool:
    if event.lease_owner != worker_id:
        return False
    if event.lease_expires_at is None:
        return False
    return event.lease_expires_at > now


def build_defer_sleep_handler(
    *,
    session: Session,
    event: Event,
    attempt_state: AttemptState,
    clock: Clock = utcnow,
) -> Callable[[BackoffContext, float], SleepDecision]:
    def sleep(ctx: BackoffContext, sleep_s: float) -> SleepDecision:
        now = clock()
        next_attempt_at = now + timedelta(seconds=sleep_s)
        last_attempt_at = attempt_state.last_attempt_at or now
        repo.mark_scheduled(
            session,
            event,
            attempt_count=attempt_state.attempt_count,
            last_attempt_at=last_attempt_at,
            next_attempt_at=next_attempt_at,
            last_error_class=ctx.klass.name,
            last_error_summary="scheduled",
        )
        if attempt_state.attempt_id is not None:
            dispatcher_repo.update_attempt_schedule(
                session,
                attempt_id=attempt_state.attempt_id,
                sleep_s=sleep_s,
                redress_event=EventName.SCHEDULED.value,
                stop_reason=StopReason.SCHEDULED.value,
            )
        session.commit()
        return SleepDecision.DEFER

    return sleep
