from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from rrlab.common.config import load_settings
from rrlab.dispatcher_api.models import Destination, Event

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
