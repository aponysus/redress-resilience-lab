from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request
from opentelemetry import trace
from pydantic import BaseModel, Field
from redress import CircuitOpenError, RetryExhaustedError

from rrlab.common.config import load_settings
from rrlab.common.metrics import (
    make_redress_log_hook,
    make_redress_metric_hook,
    record_downstream_call,
    wrap_redress_log_hook,
    wrap_redress_metric_hook,
)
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
    mode: str = "redress"
    scenario: str | None = None
    run_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class ProxyDemoRequest(BaseModel):
    run_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class ProxyBreakerDemoRequest(BaseModel):
    run_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    calls: int = Field(default=50, ge=1, le=200)
    fail_first_n: int = Field(default=1000, ge=0)


@router.post("/proxy/call")
def proxy_call(request: ProxyCallRequest, http_request: Request) -> dict[str, Any]:
    mode = _normalize_mode(request.mode)
    if mode not in {"redress", "naive"}:
        raise HTTPException(status_code=400, detail="unsupported mode")

    scenario = _normalize_scenario(request.scenario, request.payload)
    run_id = request.run_id
    _set_request_metrics_context(http_request, scenario=scenario, mode=mode, run_id=run_id)
    _set_span_attributes(scenario=scenario, mode=mode, run_id=run_id)

    if mode == "naive":
        response = _call_downstream_naive(
            request.payload,
            scenario=scenario,
            mode=mode,
            run_id=run_id,
        )
    else:
        response = _call_downstream(
            request.payload,
            scenario=scenario,
            mode=mode,
            run_id=run_id,
        )
    return _format_response(response)


@router.post("/proxy/demo/retry-after")
def proxy_demo_retry_after(request: ProxyDemoRequest, http_request: Request) -> dict[str, Any]:
    scenario = "retry-after"
    profile_response = set_profile(
        {
            "name": "rate_limit_window",
            "retry_after_mode": "seconds",
            "retry_after_seconds": 7,
        }
    )
    if profile_response.status_code >= 400:
        raise HTTPException(status_code=502, detail="failed to set downstream profile")

    run_id = request.run_id
    _set_request_metrics_context(http_request, scenario=scenario, mode="redress", run_id=run_id)
    _set_span_attributes(scenario=scenario, mode="redress", run_id=run_id)
    response = _call_downstream(
        request.payload,
        scenario=scenario,
        mode="redress",
        run_id=run_id,
    )
    return {
        "downstream_profile": profile_response.json(),
        "result": _format_response(response),
        "note": (
            'Look for retries in Prometheus: rrlab_redress_events_total{service="proxy-api",'
            'event="retry"}'
        ),
        "grafana": "http://localhost:3000",
    }


@router.post("/proxy/demo/breaker")
def proxy_demo_breaker(request: ProxyBreakerDemoRequest, http_request: Request) -> dict[str, Any]:
    scenario = "breaker"
    profile_response = set_profile(
        {
            "name": "fail_first_n_then_ok",
            "fail_first_n": request.fail_first_n,
        }
    )
    if profile_response.status_code >= 400:
        raise HTTPException(status_code=502, detail="failed to set downstream profile")

    policy = build_policy(settings)
    run_id = request.run_id
    metric_hook = wrap_redress_metric_hook(
        _metric_hook,
        {"scenario": scenario, "mode": "redress", "run_id": run_id},
    )
    log_hook = wrap_redress_log_hook(
        _log_hook,
        {"scenario": scenario, "mode": "redress", "run_id": run_id},
    )
    _set_request_metrics_context(http_request, scenario=scenario, mode="redress", run_id=run_id)
    _set_span_attributes(scenario=scenario, mode="redress", run_id=run_id)
    summary = {"success": 0, "failed": 0, "rejected": 0}

    def attempt() -> httpx.Response:
        try:
            response = post_work(request.payload)
        except Exception:  # noqa: BLE001 - re-raised for policy handling
            record_downstream_call(SERVICE_NAME, scenario, "redress", run_id, "exception")
            raise
        record_downstream_call(SERVICE_NAME, scenario, "redress", run_id, response.status_code)
        return response

    for _ in range(request.calls):
        try:
            response = policy.call(
                attempt,
                on_metric=metric_hook,
                on_log=log_hook,
                operation=OPERATION_NAME,
            )
            if response.status_code < 400:
                summary["success"] += 1
            else:
                summary["failed"] += 1
        except CircuitOpenError:
            summary["rejected"] += 1
        except RetryExhaustedError:
            summary["failed"] += 1

    return {
        "downstream_profile": profile_response.json(),
        "summary": summary,
        "note": (
            'Check Prometheus for rrlab_redress_events_total with event="circuit_opened", '
            '"circuit_rejected", and "circuit_closed".'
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


def _call_downstream(
    payload: dict[str, Any],
    *,
    scenario: str,
    mode: str,
    run_id: str | None,
) -> httpx.Response:
    policy = build_policy(settings)
    metric_hook = wrap_redress_metric_hook(
        _metric_hook,
        {"scenario": scenario, "mode": mode, "run_id": run_id},
    )
    log_hook = wrap_redress_log_hook(
        _log_hook,
        {"scenario": scenario, "mode": mode, "run_id": run_id},
    )

    def attempt() -> httpx.Response:
        try:
            response = post_work(payload)
        except Exception:  # noqa: BLE001 - re-raised for policy handling
            record_downstream_call(SERVICE_NAME, scenario, mode, run_id, "exception")
            raise
        record_downstream_call(SERVICE_NAME, scenario, mode, run_id, response.status_code)
        return response

    try:
        return policy.call(
            attempt,
            on_metric=metric_hook,
            on_log=log_hook,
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


def _call_downstream_naive(
    payload: dict[str, Any],
    *,
    scenario: str,
    mode: str,
    run_id: str | None,
) -> httpx.Response:
    max_attempts = settings.proxy_retry_max_attempts
    last_response: httpx.Response | None = None
    for _ in range(max_attempts):
        try:
            response = post_work(payload)
        except Exception:  # noqa: BLE001 - re-raised for upstream handling
            record_downstream_call(SERVICE_NAME, scenario, mode, run_id, "exception")
            raise
        record_downstream_call(SERVICE_NAME, scenario, mode, run_id, response.status_code)
        last_response = response
        if response.status_code < 400:
            return response
    if last_response is None:
        raise HTTPException(status_code=502, detail="no downstream response")
    return last_response


def _normalize_mode(mode: str) -> str:
    text = mode.strip().lower()
    if text == "work":
        return "redress"
    return text


def _normalize_scenario(scenario: str | None, payload: dict[str, Any]) -> str:
    if scenario:
        return scenario
    value = payload.get("demo")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return "manual"


def _set_span_attributes(*, scenario: str, mode: str, run_id: str | None) -> None:
    span = trace.get_current_span()
    if span is None or not span.is_recording():
        return
    span.set_attribute("rrlab.scenario", scenario)
    span.set_attribute("rrlab.mode", mode)
    if run_id:
        span.set_attribute("rrlab.run_id", run_id)


def _set_request_metrics_context(
    request: Request, *, scenario: str, mode: str, run_id: str | None
) -> None:
    request.state.rrlab_scenario = scenario
    request.state.rrlab_mode = mode
    request.state.rrlab_run_id = run_id
