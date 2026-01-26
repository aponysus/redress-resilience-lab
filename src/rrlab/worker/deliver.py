from typing import Any
from uuid import UUID

import httpx

from rrlab.dispatcher_api.models import Destination, Event

_client = httpx.Client()


def deliver_event(
    event: Event,
    destination: Destination,
    *,
    attempt_number: int,
    timeout_s: float,
) -> httpx.Response:
    headers = _build_headers(event, attempt_number)
    return _client.post(
        destination.url,
        json=_payload(event),
        headers=headers,
        timeout=timeout_s,
    )


def _build_headers(event: Event, attempt_number: int) -> dict[str, str]:
    headers: dict[str, str] = {}
    if isinstance(event.headers, dict):
        headers.update({str(key): str(value) for key, value in event.headers.items()})
    headers["X-Redress-Event-ID"] = _format_uuid(event.id)
    headers["X-Redress-Attempt"] = str(attempt_number)
    return headers


def _payload(event: Event) -> dict[str, Any]:
    if isinstance(event.payload, dict):
        return event.payload
    return {}


def _format_uuid(value: UUID) -> str:
    return str(value)
