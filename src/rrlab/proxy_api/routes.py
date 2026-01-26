from typing import Any

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from redress import CircuitOpenError, RetryExhaustedError

from rrlab.common.config import load_settings
from rrlab.common.metrics import make_redress_log_hook, make_redress_metric_hook
from rrlab.proxy_api.client import post_work, set_profile
from rrlab.proxy_api.policy import build_policy

SERVICE_NAME = "proxy-api"
OPERATION_NAME = "proxy.call"
MAX_BODY_CHARS = 500

router = APIRouter()
settings = load_settings()
_metric_hook = make_redress_metric_hook(SERVICE_NAME)
_log_hook = make_redress_log_hook(SERVICE_NAME)


class ProxyCallRequest(BaseModel):
    mode: str = "work"
    payload: dict[str, Any] = Field(default_factory=dict)


class ProxyDemoRequest(BaseModel):
    payload: dict[str, Any] = Field(default_factory=dict)


@router.post("/proxy/call")
def proxy_call(request: ProxyCallRequest) -> dict[str, Any]:
    if request.mode != "work":
        raise HTTPException(status_code=400, detail="unsupported mode")

    response = _call_downstream(request.payload)
    return _format_response(response)


@router.post("/proxy/demo/retry-after")
def proxy_demo_retry_after(request: ProxyDemoRequest) -> dict[str, Any]:
    profile_response = set_profile(
        {
            "name": "rate_limit",
            "retry_after_mode": "seconds",
            "retry_after_seconds": 7,
        }
    )
    if profile_response.status_code >= 400:
        raise HTTPException(status_code=502, detail="failed to set downstream profile")

    response = _call_downstream(request.payload)
    return {
        "downstream_profile": profile_response.json(),
        "result": _format_response(response),
        "note": (
            'Look for retries in Prometheus: rrlab_redress_events_total{service="proxy-api",'
            'event="retry"}'
        ),
        "grafana": "http://localhost:3000",
    }


@router.get("/debug/trace")
async def debug_trace() -> dict[str, object]:
    async with httpx.AsyncClient(base_url=settings.downstream_base_url) as client:
        response = await client.get("/health")
    return {
        "ok": True,
        "downstream_status": response.status_code,
        "downstream_body": response.json(),
    }


def _call_downstream(payload: dict[str, Any]) -> httpx.Response:
    policy = build_policy(settings)
    try:
        return policy.call(
            lambda: post_work(payload),
            on_metric=_metric_hook,
            on_log=_log_hook,
            operation=OPERATION_NAME,
        )
    except CircuitOpenError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RetryExhaustedError as exc:
        detail = {
            "error": "retries_exhausted",
            "stop_reason": exc.stop_reason.value,
            "attempts": exc.attempts,
        }
        raise HTTPException(status_code=502, detail=detail) from exc


def _format_response(response: httpx.Response) -> dict[str, Any]:
    body_text = response.text
    truncated = False
    if len(body_text) > MAX_BODY_CHARS:
        body_text = f"{body_text[:MAX_BODY_CHARS]}..."
        truncated = True

    retry_after = response.headers.get("Retry-After")
    headers: dict[str, str] = {}
    if retry_after is not None:
        headers["retry-after"] = retry_after

    return {
        "status_code": response.status_code,
        "retry_after": retry_after,
        "headers": headers,
        "body": body_text,
        "body_truncated": truncated,
    }
