from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from redress import BackoffContext, Classification, ErrorClass, SleepDecision

from rrlab.worker import leasing, repo


def test_defer_sleep_handler_persists_schedule(monkeypatch) -> None:
    now = datetime(2026, 1, 25, 12, 0, 0, tzinfo=timezone.utc)
    last_attempt_at = now - timedelta(seconds=1)
    attempt_state = leasing.AttemptState(attempt_count=3, last_attempt_at=last_attempt_at)
    event = object()
    session = SimpleNamespace(commit=mock.Mock())
    called: dict[str, object] = {}

    def fake_mark_scheduled(
        session_arg,
        event_arg,
        *,
        attempt_count,
        last_attempt_at,
        next_attempt_at,
        last_error_class,
        last_error_summary,
    ) -> None:
        called["session"] = session_arg
        called["event"] = event_arg
        called["attempt_count"] = attempt_count
        called["last_attempt_at"] = last_attempt_at
        called["next_attempt_at"] = next_attempt_at
        called["last_error_class"] = last_error_class
        called["last_error_summary"] = last_error_summary

    monkeypatch.setattr(repo, "mark_scheduled", fake_mark_scheduled)

    handler = leasing.build_defer_sleep_handler(
        session=session,
        event=event,
        attempt_state=attempt_state,
        clock=lambda: now,
    )

    ctx = BackoffContext(
        attempt=1,
        classification=Classification(ErrorClass.RATE_LIMIT, retry_after_s=7.0),
        prev_sleep_s=None,
        remaining_s=None,
        cause="result",
    )

    decision = handler(ctx, 7.0)

    assert decision is SleepDecision.DEFER
    assert called["session"] is session
    assert called["event"] is event
    assert called["attempt_count"] == 3
    assert called["last_attempt_at"] == last_attempt_at
    assert called["next_attempt_at"] == now + timedelta(seconds=7)
    assert called["last_error_class"] == "RATE_LIMIT"
    assert called["last_error_summary"] == "scheduled"
    session.commit.assert_called_once()
