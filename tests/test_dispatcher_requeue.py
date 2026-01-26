from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from rrlab.dispatcher_api import repo
from rrlab.dispatcher_api.db import get_session
from rrlab.dispatcher_api.main import app


def _override_session():
    yield object()


class FakeEvent:
    def __init__(self) -> None:
        now = datetime.now(timezone.utc)
        self.id = uuid4()
        self.destination_id = uuid4()
        self.source = "demo"
        self.payload = {}
        self.headers = {}
        self.status = "FAILED"
        self.created_at = now
        self.updated_at = now
        self.available_at = now
        self.next_attempt_at = now
        self.attempt_count = 3
        self.last_attempt_at = now
        self.last_error_class = "SERVER_ERROR"
        self.last_error_summary = "status=500"
        self.terminal_stop_reason = "MAX_ATTEMPTS_GLOBAL"
        self.lease_owner = "worker-1"
        self.lease_expires_at = now


def test_requeue_resets_event_and_clears_attempts(monkeypatch) -> None:
    fake_event = FakeEvent()
    called = {"deleted": False, "requeued": False}

    monkeypatch.setattr(repo, "get_event", lambda _session, _event_id: fake_event)

    def fake_delete_attempts(_session, _event_id) -> None:
        called["deleted"] = True

    def fake_requeue_event(_session, event):
        called["requeued"] = True
        event.status = "PENDING"
        event.attempt_count = 0
        event.next_attempt_at = None
        event.last_attempt_at = None
        event.last_error_class = None
        event.last_error_summary = None
        event.terminal_stop_reason = None
        event.lease_owner = None
        event.lease_expires_at = None
        return event

    monkeypatch.setattr(repo, "delete_attempts", fake_delete_attempts)
    monkeypatch.setattr(repo, "requeue_event", fake_requeue_event)
    app.dependency_overrides[get_session] = _override_session

    try:
        client = TestClient(app)
        response = client.post(f"/events/{fake_event.id}/requeue")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "PENDING"
        assert payload["attempt_count"] == 0
        assert called["deleted"] is True
        assert called["requeued"] is True
    finally:
        app.dependency_overrides.clear()
