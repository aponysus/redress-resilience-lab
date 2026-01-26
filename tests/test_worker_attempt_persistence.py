from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from rrlab.worker import attempts as worker_attempts
from rrlab.worker.attempts import run_delivery_attempt
from rrlab.worker.leasing import AttemptState


class FakeEvent:
    def __init__(self) -> None:
        self.id = uuid4()
        self.headers = {}
        self.payload = {}


class FakeDestination:
    def __init__(self) -> None:
        self.url = "http://downstream.test/work"


def test_attempt_persistence_result(monkeypatch) -> None:
    event = FakeEvent()
    destination = FakeDestination()
    attempt_state = AttemptState(attempt_count=0)
    attempt_id = uuid4()
    called: dict[str, object] = {}

    def fake_create_attempt_start(session, *, event_id, attempt, started_at):
        called["start"] = {
            "event_id": event_id,
            "attempt": attempt,
            "started_at": started_at,
        }
        return SimpleNamespace(id=attempt_id)

    def fake_finish_attempt(session, *, attempt_id, ended_at, duration_ms, **kwargs):
        called["finish"] = {
            "attempt_id": attempt_id,
            "ended_at": ended_at,
            "duration_ms": duration_ms,
            **kwargs,
        }

    def deliver_result(event, destination, attempt_number, timeout_s):
        request = httpx.Request("POST", destination.url)
        return httpx.Response(500, request=request)

    monkeypatch.setattr(
        worker_attempts.dispatcher_repo, "create_attempt_start", fake_create_attempt_start
    )
    monkeypatch.setattr(worker_attempts.dispatcher_repo, "finish_attempt", fake_finish_attempt)

    response = run_delivery_attempt(
        object(),
        event,
        destination,
        attempt_state,
        timeout_s=1.0,
        deliver_fn=deliver_result,
    )

    assert response.status_code == 500
    assert attempt_state.attempt_count == 1
    assert attempt_state.attempt_id == attempt_id
    finish = called["finish"]
    assert finish["error_class"] == "SERVER_ERROR"
    assert finish["cause"] == "result"
    assert finish["http_status"] == 500
    assert finish["exception_type"] is None
    assert finish["summary"] == "status=500"
    assert isinstance(finish["duration_ms"], int)


def test_attempt_persistence_exception(monkeypatch) -> None:
    event = FakeEvent()
    destination = FakeDestination()
    attempt_state = AttemptState(attempt_count=0)
    attempt_id = uuid4()
    called: dict[str, object] = {}

    def fake_create_attempt_start(session, *, event_id, attempt, started_at):
        called["start"] = {
            "event_id": event_id,
            "attempt": attempt,
            "started_at": started_at,
        }
        return SimpleNamespace(id=attempt_id)

    def fake_finish_attempt(session, *, attempt_id, ended_at, duration_ms, **kwargs):
        called["finish"] = {
            "attempt_id": attempt_id,
            "ended_at": ended_at,
            "duration_ms": duration_ms,
            **kwargs,
        }

    def deliver_exception(event, destination, attempt_number, timeout_s):
        request = httpx.Request("POST", destination.url)
        raise httpx.ConnectError("boom", request=request)

    monkeypatch.setattr(
        worker_attempts.dispatcher_repo, "create_attempt_start", fake_create_attempt_start
    )
    monkeypatch.setattr(worker_attempts.dispatcher_repo, "finish_attempt", fake_finish_attempt)

    with pytest.raises(httpx.ConnectError):
        run_delivery_attempt(
            object(),
            event,
            destination,
            attempt_state,
            timeout_s=1.0,
            deliver_fn=deliver_exception,
        )

    assert attempt_state.attempt_count == 1
    assert attempt_state.attempt_id == attempt_id
    finish = called["finish"]
    assert finish["error_class"] == "TRANSIENT"
    assert finish["cause"] == "exception"
    assert finish["exception_type"] == "ConnectError"
    assert finish["http_status"] is None
    assert finish["summary"] == "ConnectError"
    assert isinstance(finish["duration_ms"], int)
