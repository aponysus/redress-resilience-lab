import os
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from rrlab.scenario import http

DEFAULT_DISPATCHER_URL = "http://localhost:8080"
DEFAULT_PROXY_URL = "http://localhost:8081"
DEFAULT_DOWNSTREAM_URL = "http://localhost:8082"
DEFAULT_GRAFANA_URL = "http://localhost:3000"
DEFAULT_POLL_INTERVAL_S = 1.0
DEFAULT_POLL_TIMEOUT_S = 60.0
DEFAULT_BREAKER_RECOVERY_TIMEOUT_S = 15.0


class DemoError(RuntimeError):
    pass


@dataclass(frozen=True)
class DemoContext:
    downstream_url: str
    dispatcher_url: str
    proxy_url: str
    grafana_url: str
    poll_interval_s: float
    poll_timeout_s: float
    breaker_recovery_timeout_s: float


@dataclass(frozen=True)
class DemoResult:
    name: str
    summary: list[str]
    links: list[str]
    grafana: list[str]


sleep = time.sleep


def build_context(args) -> DemoContext:
    recovery_default = os.getenv("RRLAB_BREAKER_RECOVERY_TIMEOUT_S")
    recovery = (
        float(recovery_default)
        if recovery_default is not None
        else DEFAULT_BREAKER_RECOVERY_TIMEOUT_S
    )
    return DemoContext(
        downstream_url=args.downstream_url,
        dispatcher_url=args.dispatcher_url,
        proxy_url=args.proxy_url,
        grafana_url=args.grafana_url,
        poll_interval_s=args.poll_interval,
        poll_timeout_s=args.timeout,
        breaker_recovery_timeout_s=recovery,
    )


def demo_retry_after(ctx: DemoContext) -> DemoResult:
    set_profile(
        ctx,
        {
            "name": "rate_limit",
            "retry_after_mode": "seconds",
            "retry_after_seconds": 7,
        },
    )
    response = http.post_json(
        f"{ctx.proxy_url}/proxy/call",
        {"mode": "work", "payload": {"demo": "retry-after"}},
    )
    if not isinstance(response, dict):
        raise DemoError("proxy call returned unexpected payload")

    status_code = response.get("status_code")
    summary = [
        "Downstream profile: rate_limit (Retry-After=7s)",
        f"Proxy call status: {status_code}",
        "Expected redress events: retry -> success",
    ]
    links = [f"{ctx.proxy_url}/proxy/call"]
    grafana = [
        "Dashboard: RRLab Smoke -> HTTP Requests panel (service=proxy-api)",
    ]
    return DemoResult(
        name="retry-after",
        summary=summary,
        links=links,
        grafana=grafana,
    )


def demo_defer(ctx: DemoContext) -> DemoResult:
    set_profile(ctx, {"name": "fail_first_n_then_ok", "fail_first_n": 2})
    event_id = ingest_event(ctx, {"demo": "defer"})
    event = wait_for_status(ctx, event_id, {"DELIVERED", "FAILED"})

    summary = [
        "Downstream profile: fail_first_n_then_ok (fail_first_n=2)",
        f"Final status: {event.get('status')}",
        f"Attempts: {event.get('attempt_count')}",
    ]
    links = [
        f"{ctx.dispatcher_url}/events/{event_id}",
        f"{ctx.dispatcher_url}/events/{event_id}/timeline",
    ]
    grafana = [
        "Dashboard: RRLab Smoke -> HTTP Requests panel (service=dispatcher-api)",
    ]
    return DemoResult(name="defer", summary=summary, links=links, grafana=grafana)


def demo_defer_crashproof(ctx: DemoContext) -> DemoResult:
    set_profile(ctx, {"name": "fail_first_n_then_ok", "fail_first_n": 100})
    event_id = ingest_event(ctx, {"demo": "defer-crashproof"})
    scheduled = wait_for_scheduled(ctx, event_id)
    attempt_count = scheduled.get("attempt_count")
    attempts_before = len(get_attempts(ctx, event_id))

    docker_compose(["stop", "worker"])
    next_attempt_at = scheduled.get("next_attempt_at")
    if not next_attempt_at:
        raise DemoError("missing next_attempt_at for scheduled event")
    wait_until_after(next_attempt_at, slop_s=1.0)

    still_scheduled = get_event(ctx, event_id)
    attempts_after = len(get_attempts(ctx, event_id))
    if still_scheduled.get("status") != "SCHEDULED":
        raise DemoError("event changed state while worker stopped")
    if still_scheduled.get("attempt_count") != attempt_count:
        raise DemoError("attempt_count changed while worker stopped")
    if attempts_after != attempts_before:
        raise DemoError("attempt list changed while worker stopped")

    set_profile(ctx, {"name": "ok"})
    docker_compose(["start", "worker"])
    delivered = wait_for_status(ctx, event_id, {"DELIVERED", "FAILED"})

    summary = [
        "Downstream profile: fail_first_n_then_ok (fail_first_n=100) -> ok",
        f"Final status: {delivered.get('status')}",
        f"Attempts: {delivered.get('attempt_count')}",
    ]
    links = [
        f"{ctx.dispatcher_url}/events/{event_id}",
        f"{ctx.dispatcher_url}/events/{event_id}/timeline",
    ]
    grafana = [
        "Dashboard: RRLab Smoke -> HTTP Requests panel (service=worker)",
    ]
    return DemoResult(
        name="defer-crashproof",
        summary=summary,
        links=links,
        grafana=grafana,
    )


def demo_breaker(ctx: DemoContext) -> DemoResult:
    set_profile(ctx, {"name": "fail_first_n_then_ok", "fail_first_n": 1000})
    worker_demo = http.post_json(
        f"{ctx.dispatcher_url}/admin/demo/breaker",
        {"count": 5, "fail_first_n": 1000},
    )
    if not isinstance(worker_demo, dict):
        raise DemoError("dispatcher breaker demo returned unexpected payload")
    proxy_demo = http.post_json(
        f"{ctx.proxy_url}/proxy/demo/breaker",
        {"calls": 50, "fail_first_n": 1000, "payload": {"demo": "breaker"}},
    )
    if not isinstance(proxy_demo, dict):
        raise DemoError("proxy breaker demo returned unexpected payload")

    set_profile(ctx, {"name": "ok"})
    sleep(ctx.breaker_recovery_timeout_s + 1.0)
    with httpx.Client(timeout=5.0) as client:
        probe_response = client.post(
            f"{ctx.proxy_url}/proxy/call",
            json={"mode": "work", "payload": {"demo": "breaker-recovery"}},
        )
    try:
        probe_payload = probe_response.json()
    except ValueError:
        probe_payload = {}
    if not isinstance(probe_payload, dict):
        probe_payload = {}
    probe_status = probe_payload.get("status_code", probe_response.status_code)

    events = worker_demo.get("events", [])
    links = []
    if isinstance(events, list):
        for event_id in events:
            links.append(f"{ctx.dispatcher_url}/events/{event_id}")
            links.append(f"{ctx.dispatcher_url}/events/{event_id}/timeline")

    summary = [
        "Downstream profile: fail_first_n_then_ok (fail_first_n=1000) -> ok",
        f"Proxy breaker summary: {proxy_demo.get('summary')}",
        f"Recovery probe status: {probe_status}",
    ]
    grafana = [
        "Dashboard: RRLab Smoke -> HTTP Requests panel (service=proxy-api)",
        "Metrics: rrlab_redress_events_total event=circuit_opened/circuit_rejected/circuit_closed",
    ]
    return DemoResult(name="breaker", summary=summary, links=links, grafana=grafana)


def demo_abort(ctx: DemoContext) -> DemoResult:
    set_profile(ctx, {"name": "fail_first_n_then_ok", "fail_first_n": 1000})
    event_ids = [ingest_event(ctx, {"demo": "abort", "n": idx}) for idx in range(5)]
    wait_for_any_lease(ctx, event_ids)
    docker_compose(["kill", "-s", "SIGTERM", "worker"])
    wait_for_leases_released(ctx, event_ids)
    docker_compose(["start", "worker"])

    links = [f"{ctx.dispatcher_url}/events/{event_id}" for event_id in event_ids]
    summary = [
        "Downstream profile: fail_first_n_then_ok (fail_first_n=1000)",
        "Sent SIGTERM to worker and verified leases released",
        "Worker restarted",
    ]
    grafana = [
        "Dashboard: RRLab Smoke -> HTTP Requests panel (service=worker)",
    ]
    return DemoResult(name="abort", summary=summary, links=links, grafana=grafana)


def demo_timeline(ctx: DemoContext) -> DemoResult:
    set_profile(ctx, {"name": "fail_first_n_then_ok", "fail_first_n": 1})
    event_id = ingest_event(ctx, {"demo": "timeline"})
    event = wait_for_status(ctx, event_id, {"DELIVERED", "FAILED"})

    summary = [
        "Downstream profile: fail_first_n_then_ok (fail_first_n=1)",
        f"Final status: {event.get('status')}",
        f"Attempts: {event.get('attempt_count')}",
    ]
    links = [
        f"{ctx.dispatcher_url}/events/{event_id}",
        f"{ctx.dispatcher_url}/events/{event_id}/timeline",
    ]
    grafana = [
        "Dashboard: RRLab Smoke -> HTTP Requests panel (service=worker)",
    ]
    return DemoResult(name="timeline", summary=summary, links=links, grafana=grafana)


def demo_load(ctx: DemoContext, *, seconds: int, rps: int) -> DemoResult:
    set_profile(ctx, {"name": "ok"})
    end_time = time.time() + seconds
    interval = 1.0 / max(rps, 1)
    next_call = time.time()
    counts = {"success": 0, "failed": 0}

    with httpx.Client(timeout=5.0) as client:
        while time.time() < end_time:
            now = time.time()
            if now < next_call:
                sleep(next_call - now)
            next_call += interval
            response = client.post(
                f"{ctx.proxy_url}/proxy/call",
                json={"mode": "work", "payload": {"demo": "load"}},
            )
            if response.status_code < 400:
                counts["success"] += 1
            else:
                counts["failed"] += 1

    summary = [
        "Downstream profile: ok",
        f"Duration: {seconds}s @ {rps} rps",
        f"Results: {counts}",
    ]
    links = [f"{ctx.proxy_url}/proxy/call"]
    grafana = [
        "Dashboard: RRLab Smoke -> HTTP Requests panel (service=proxy-api)",
    ]
    return DemoResult(name="load", summary=summary, links=links, grafana=grafana)


def run_demo(name: str, ctx: DemoContext, args) -> DemoResult:
    if name == "retry-after":
        return demo_retry_after(ctx)
    if name == "defer":
        return demo_defer(ctx)
    if name == "defer-crashproof":
        return demo_defer_crashproof(ctx)
    if name == "breaker":
        return demo_breaker(ctx)
    if name == "abort":
        return demo_abort(ctx)
    if name == "timeline":
        return demo_timeline(ctx)
    if name == "load":
        return demo_load(ctx, seconds=args.seconds, rps=args.rps)
    raise DemoError(f"unknown demo: {name}")


def set_profile(ctx: DemoContext, profile: dict[str, Any]) -> dict[str, Any]:
    payload = http.post_json(f"{ctx.downstream_url}/admin/profile", profile)
    if not isinstance(payload, dict):
        raise DemoError("downstream profile response was not JSON object")
    return payload


def ingest_event(ctx: DemoContext, payload: dict[str, Any]) -> str:
    response = http.post_json(
        f"{ctx.dispatcher_url}/events",
        {
            "source": "demo",
            "destination": "default",
            "payload": payload,
        },
    )
    if not isinstance(response, dict):
        raise DemoError("dispatcher ingest response was not JSON object")
    event_id = response.get("id")
    if not event_id:
        raise DemoError("dispatcher ingest missing id")
    return str(event_id)


def get_event(ctx: DemoContext, event_id: str) -> dict[str, Any]:
    response = http.get_json(f"{ctx.dispatcher_url}/events/{event_id}")
    if not isinstance(response, dict):
        raise DemoError("event response was not JSON object")
    return response


def get_attempts(ctx: DemoContext, event_id: str) -> list[dict[str, Any]]:
    response = http.get_json(f"{ctx.dispatcher_url}/events/{event_id}/attempts")
    if not isinstance(response, list):
        raise DemoError("attempts response was not JSON list")
    return response


def wait_for_status(ctx: DemoContext, event_id: str, statuses: set[str]) -> dict[str, Any]:
    deadline = time.time() + ctx.poll_timeout_s
    while time.time() < deadline:
        event = get_event(ctx, event_id)
        if event.get("status") in statuses:
            return event
        sleep(ctx.poll_interval_s)
    raise DemoError("timed out waiting for event status")


def wait_for_scheduled(ctx: DemoContext, event_id: str) -> dict[str, Any]:
    deadline = time.time() + ctx.poll_timeout_s
    while time.time() < deadline:
        event = get_event(ctx, event_id)
        if event.get("status") == "SCHEDULED" and event.get("next_attempt_at"):
            return event
        sleep(ctx.poll_interval_s)
    raise DemoError("timed out waiting for scheduled event")


def wait_for_any_lease(ctx: DemoContext, event_ids: list[str]) -> None:
    deadline = time.time() + ctx.poll_timeout_s
    while time.time() < deadline:
        for event_id in event_ids:
            event = get_event(ctx, event_id)
            if event.get("lease_owner"):
                return
        sleep(ctx.poll_interval_s)
    raise DemoError("timed out waiting for worker to acquire a lease")


def wait_for_leases_released(ctx: DemoContext, event_ids: list[str]) -> None:
    deadline = time.time() + ctx.poll_timeout_s
    while time.time() < deadline:
        released = True
        for event_id in event_ids:
            event = get_event(ctx, event_id)
            if event.get("status") == "DELIVERING":
                released = False
            if event.get("lease_owner") is not None:
                released = False
        if released:
            return
        sleep(ctx.poll_interval_s)
    raise DemoError("timed out waiting for leases to release")


def wait_until_after(timestamp: str, *, slop_s: float) -> None:
    dt = datetime.fromisoformat(timestamp)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    wait_s = (dt - datetime.now(timezone.utc)).total_seconds() + slop_s
    if wait_s > 0:
        sleep(wait_s)


def docker_compose(args: list[str]) -> None:
    try:
        subprocess.run(["docker", "compose", *args], check=True)
    except FileNotFoundError as exc:
        raise DemoError("docker CLI not found") from exc
    except subprocess.CalledProcessError as exc:
        raise DemoError(f"docker compose failed: {exc}") from exc
