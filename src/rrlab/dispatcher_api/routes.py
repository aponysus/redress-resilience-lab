from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from rrlab.common.config import load_settings
from rrlab.common.metrics import (
    record_demo_active,
    record_demo_phase,
    record_demo_run,
    record_demo_summary,
)
from rrlab.dispatcher_api import repo
from rrlab.dispatcher_api.db import get_session

router = APIRouter()
SessionDep = Annotated[Session, Depends(get_session)]
settings = load_settings()
_downstream_client = httpx.Client(base_url=settings.downstream_base_url, timeout=10.0)


class EventCreateRequest(BaseModel):
    source: str
    destination: str = "default"
    payload: dict[str, Any] = Field(default_factory=dict)
    headers: dict[str, str] | None = None


class EventCreateResponse(BaseModel):
    id: UUID
    status: str


class EventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    destination_id: UUID
    source: str
    payload: dict[str, Any]
    headers: dict[str, str]
    status: str
    created_at: datetime
    updated_at: datetime
    available_at: datetime
    next_attempt_at: datetime | None
    attempt_count: int
    last_attempt_at: datetime | None
    last_error_class: str | None
    last_error_summary: str | None
    terminal_stop_reason: str | None
    lease_owner: str | None
    lease_expires_at: datetime | None


class DestinationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    url: str
    created_at: datetime


class DestinationCreateRequest(BaseModel):
    name: str
    url: str


class AttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    event_id: UUID
    attempt: int
    started_at: datetime
    ended_at: datetime | None
    duration_ms: int | None
    redress_event: str | None
    error_class: str | None
    stop_reason: str | None
    cause: str | None
    sleep_s: float | None
    http_status: int | None
    exception_type: str | None
    summary: str | None


class BreakerDemoRequest(BaseModel):
    count: int = Field(default=20, ge=1, le=200)
    fail_first_n: int = Field(default=1000, ge=0)
    run_id: str | None = None


class DemoStartRequest(BaseModel):
    demo: str
    mode: str = "redress"
    run_id: str


class DemoStopRequest(BaseModel):
    demo: str
    mode: str = "redress"
    run_id: str


class DemoPhaseRequest(BaseModel):
    demo: str
    mode: str = "redress"
    run_id: str
    phase: str
    active: bool = True


class DemoSummaryRequest(BaseModel):
    demo: str
    mode: str = "redress"
    run_id: str
    success_count: float = 0.0
    downstream_calls: float = 0.0
    downstream_429: float = 0.0
    retries: float = 0.0
    circuit_rejects: float = 0.0
    duration_s: float = 0.0


@router.post("/events", response_model=EventCreateResponse)
def create_event(
    request: EventCreateRequest,
    session: SessionDep,
) -> EventCreateResponse:
    destination = _resolve_destination(session, request.destination)
    event = repo.create_event(
        session,
        destination=destination,
        source=request.source,
        payload=request.payload,
        headers=request.headers,
    )
    return EventCreateResponse(id=event.id, status=event.status)


@router.get("/events/{event_id}", response_model=EventResponse)
def get_event(event_id: UUID, session: SessionDep) -> EventResponse:
    event = repo.get_event(session, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="event not found")
    return EventResponse.model_validate(event)


@router.get("/destinations", response_model=list[DestinationResponse])
def list_destinations(session: SessionDep) -> list[DestinationResponse]:
    repo.get_or_create_default_destination(session)
    destinations = repo.list_destinations(session)
    return [DestinationResponse.model_validate(dest) for dest in destinations]


@router.post("/destinations", response_model=DestinationResponse)
def create_destination(
    request: DestinationCreateRequest,
    session: SessionDep,
) -> DestinationResponse:
    existing = repo.get_destination_by_name(session, request.name)
    if existing is not None:
        raise HTTPException(status_code=409, detail="destination already exists")
    destination = repo.create_destination(session, name=request.name, url=request.url)
    return DestinationResponse.model_validate(destination)


@router.get("/events/{event_id}/attempts", response_model=list[AttemptResponse])
def list_event_attempts(event_id: UUID, session: SessionDep) -> list[AttemptResponse]:
    event = repo.get_event(session, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="event not found")
    attempts = repo.list_attempts(session, event_id)
    return [AttemptResponse.model_validate(attempt) for attempt in attempts]


@router.get("/events/{event_id}/timeline", response_model=list[AttemptResponse])
def list_event_timeline(event_id: UUID, session: SessionDep) -> list[AttemptResponse]:
    return list_event_attempts(event_id, session)


@router.post("/events/{event_id}/requeue", response_model=EventResponse)
def requeue_event(event_id: UUID, session: SessionDep) -> EventResponse:
    event = repo.get_event(session, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="event not found")
    repo.delete_attempts(session, event_id)
    repo.requeue_event(session, event)
    return EventResponse.model_validate(event)


@router.post("/admin/demo/breaker")
def demo_breaker(request: BreakerDemoRequest, session: SessionDep) -> dict[str, Any]:
    profile_payload = {
        "name": "fail_first_n_then_ok",
        "fail_first_n": request.fail_first_n,
    }
    try:
        response = _downstream_client.post("/admin/profile", json=profile_payload)
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail="failed to set downstream profile") from exc

    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail="failed to set downstream profile")

    destination = repo.get_or_create_default_destination(session)
    events: list[str] = []
    for _ in range(request.count):
        payload: dict[str, Any] = {"demo": "breaker"}
        if request.run_id:
            payload["run_id"] = request.run_id
        event = repo.create_event(
            session,
            destination=destination,
            source="demo",
            payload=payload,
            headers=None,
        )
        events.append(str(event.id))

    return {
        "downstream_profile": response.json(),
        "count": request.count,
        "events": events,
    }


@router.post("/admin/demo/start")
def demo_start(request: DemoStartRequest) -> dict[str, Any]:
    record_demo_run("dispatcher-api", request.demo, request.mode, request.run_id)
    record_demo_active("dispatcher-api", request.demo, request.mode, request.run_id, active=True)
    return {"ok": True}


@router.post("/admin/demo/stop")
def demo_stop(request: DemoStopRequest) -> dict[str, Any]:
    record_demo_active("dispatcher-api", request.demo, request.mode, request.run_id, active=False)
    return {"ok": True}


@router.post("/admin/demo/phase")
def demo_phase(request: DemoPhaseRequest) -> dict[str, Any]:
    record_demo_phase(
        "dispatcher-api",
        request.demo,
        request.mode,
        request.run_id,
        request.phase,
        active=request.active,
    )
    return {"ok": True}


@router.post("/admin/demo/summary")
def demo_summary(request: DemoSummaryRequest) -> dict[str, Any]:
    record_demo_summary(
        "dispatcher-api",
        request.demo,
        request.mode,
        request.run_id,
        success_count=request.success_count,
        downstream_calls=request.downstream_calls,
        downstream_429=request.downstream_429,
        retries=request.retries,
        circuit_rejects=request.circuit_rejects,
        duration_s=request.duration_s,
    )
    return {"ok": True}


def _resolve_destination(session: Session, name: str):
    if name == repo.DEFAULT_DESTINATION_NAME:
        return repo.get_or_create_default_destination(session)

    destination = repo.get_destination_by_name(session, name)
    if destination is None:
        raise HTTPException(status_code=404, detail="destination not found")
    return destination
