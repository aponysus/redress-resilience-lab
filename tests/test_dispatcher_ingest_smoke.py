from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from rrlab.dispatcher_api import repo
from rrlab.dispatcher_api.db import get_session
from rrlab.dispatcher_api.main import app


class FakeDestination:
    def __init__(self, dest_id: UUID | None = None) -> None:
        self.id = dest_id or uuid4()
        self.name = "default"
        self.url = "http://downstream-sim:8082/work"
        self.created_at = datetime.now(timezone.utc)


class FakeEvent:
    def __init__(self, event_id: UUID | None = None) -> None:
        now = datetime.now(timezone.utc)
        self.id = event_id or uuid4()
        self.destination_id = uuid4()
        self.source = "demo"
        self.payload = {}
        self.headers = {}
        self.status = "PENDING"
        self.created_at = now
        self.updated_at = now
        self.available_at = now
        self.next_attempt_at = None
        self.attempt_count = 0
        self.last_attempt_at = None
        self.last_error_class = None
        self.last_error_summary = None
        self.terminal_stop_reason = None
        self.lease_owner = None
        self.lease_expires_at = None


def _override_session():
    yield object()


def test_ingest_event_smoke(monkeypatch) -> None:
    fake_destination = FakeDestination()
    fake_event = FakeEvent()

    monkeypatch.setattr(
        repo,
        "get_or_create_default_destination",
        lambda _session: fake_destination,
    )
    monkeypatch.setattr(repo, "create_event", lambda _session, **_kwargs: fake_event)
    app.dependency_overrides[get_session] = _override_session

    try:
        client = TestClient(app)
        response = client.post(
            "/events",
            json={
                "source": "demo",
                "destination": "default",
                "payload": {"hello": "world"},
                "headers": {"x-trace-id": "abc"},
            },
        )
        assert response.status_code == 200
        assert response.json() == {"id": str(fake_event.id), "status": "PENDING"}
    finally:
        app.dependency_overrides.clear()


def test_get_event_smoke(monkeypatch) -> None:
    fake_event = FakeEvent()

    monkeypatch.setattr(repo, "get_event", lambda _session, _event_id: fake_event)
    app.dependency_overrides[get_session] = _override_session

    try:
        client = TestClient(app)
        response = client.get(f"/events/{fake_event.id}")
        assert response.status_code == 200
        payload = response.json()
        assert payload["id"] == str(fake_event.id)
        assert payload["status"] == "PENDING"
    finally:
        app.dependency_overrides.clear()
