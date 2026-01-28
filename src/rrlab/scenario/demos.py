import os
import subprocess
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from rrlab.scenario import http

DEFAULT_DISPATCHER_URL = "http://localhost:8080"
DEFAULT_PROXY_URL = "http://localhost:8081"
DEFAULT_DOWNSTREAM_URL = "http://localhost:8082"
DEFAULT_GRAFANA_URL = "http://localhost:3000"
DEFAULT_WORKER_METRICS_URL = "http://localhost:9100/metrics"
DEFAULT_POLL_INTERVAL_S = 1.0
DEFAULT_POLL_TIMEOUT_S = 60.0
DEFAULT_BREAKER_RECOVERY_TIMEOUT_S = 15.0
DEFAULT_RETRY_AFTER_COUNT = 3
DEFAULT_BREAKER_COUNT = 50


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
    mode: str | None
    summary: list[str]
    report: list[str]
    links: list[str]
    grafana: list[str]


SUPPORTED_MODES = {
    "retry-after": {"redress", "naive", "compare"},
    "defer": {"redress"},
    "defer-crashproof": {"redress", "naive", "compare"},
    "breaker": {"redress", "naive", "compare"},
    "abort": {"redress"},
    "timeline": {"redress"},
    "load": {"redress"},
}


sleep = time.sleep


def _status(message: str) -> None:
    print(f"[demo] {message}", flush=True)


@dataclass(frozen=True)
class MetricsSnapshot:
    redress_events: dict[str, float]
    downstream_calls: dict[str, float]


@dataclass(frozen=True)
class DemoSummary:
    success_count: float
    downstream_calls: float
    downstream_429: float
    retries: float
    circuit_rejects: float
    duration_s: float


@dataclass
class ReportTracker:
    scenario: str
    mode: str
    service: str
    metrics_url: str | None
    run_id: str
    started_at: float
    start_snapshot: MetricsSnapshot | None
    summary: DemoSummary | None = None

    @classmethod
    def start(
        cls,
        *,
        scenario: str,
        mode: str,
        service: str,
        metrics_url: str | None,
        run_id: str,
    ) -> "ReportTracker":
        snapshot = _collect_metrics(metrics_url, service, scenario, mode, run_id)
        return cls(
            scenario=scenario,
            mode=mode,
            service=service,
            metrics_url=metrics_url,
            run_id=run_id,
            started_at=time.time(),
            start_snapshot=snapshot,
        )

    def finish(self, *, success: bool, attempts: int | None = None) -> list[str]:
        elapsed = time.time() - self.started_at
        lines = [
            f"success: {success}",
            f"time_to_success_s: {elapsed:.2f}",
            f"run_id: {self.run_id}",
        ]
        if attempts is not None:
            lines.append(f"attempts: {attempts}")

        if self.metrics_url is None:
            lines.append("metrics: unavailable")
            return lines

        end_snapshot = _collect_metrics(
            self.metrics_url,
            self.service,
            self.scenario,
            self.mode,
            self.run_id,
        )
        if end_snapshot is None or self.start_snapshot is None:
            lines.append("metrics: unavailable")
            return lines

        events_delta, events_reset = _delta_counts(
            self.start_snapshot.redress_events, end_snapshot.redress_events
        )
        calls_delta, calls_reset = _delta_counts(
            self.start_snapshot.downstream_calls, end_snapshot.downstream_calls
        )
        if events_reset or calls_reset:
            lines.append("metrics_reset: true")

        total_calls = int(sum(calls_delta.values()))
        if total_calls:
            status_summary = _summarize_downstream_calls(calls_delta)
            lines.append(f"downstream_calls: total={total_calls} {status_summary}")
        else:
            lines.append("downstream_calls: total=0")

        decisions = _summarize_decisions(events_delta)
        if decisions:
            lines.append(f"decisions: {decisions}")

        success_count = _count_successes(calls_delta)
        downstream_calls = sum(calls_delta.values())
        self.summary = DemoSummary(
            success_count=success_count,
            downstream_calls=downstream_calls,
            downstream_429=calls_delta.get("429", 0.0),
            retries=events_delta.get("retry", 0.0),
            circuit_rejects=events_delta.get("circuit_rejected", 0.0),
            duration_s=elapsed,
        )
        return lines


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


def demo_retry_after(
    ctx: DemoContext, *, mode: str, count: int = DEFAULT_RETRY_AFTER_COUNT, run_id: str
) -> DemoResult:
    reporter = ReportTracker.start(
        scenario="retry-after",
        mode=mode,
        service="proxy-api",
        metrics_url=f"{ctx.proxy_url}/metrics",
        run_id=run_id,
    )
    if count < 1:
        raise DemoError("count must be >= 1")
    _set_demo_phase(ctx, "retry-after", mode, run_id, "setup", active=True)
    _status("Setting downstream profile: rate_limit_window (Retry-After=7s)")
    set_profile(
        ctx,
        {
            "name": "rate_limit_window",
            "retry_after_mode": "seconds",
            "retry_after_seconds": 7,
        },
    )
    _set_demo_phase(ctx, "retry-after", mode, run_id, "setup", active=False)

    _set_demo_phase(ctx, "retry-after", mode, run_id, "inject", active=True)
    responses: list[int] = []
    last_status = None
    for idx in range(count):
        _status(f"Calling proxy in {mode} mode ({idx + 1}/{count})")
        status_code, response = http.post_json_allow_error(
            f"{ctx.proxy_url}/proxy/call",
            {
                "mode": mode,
                "scenario": "retry-after",
                "run_id": run_id,
                "payload": {"demo": "retry-after", "run_id": run_id},
            },
        )
        if not isinstance(response, dict):
            raise DemoError("proxy call returned unexpected payload")
        response_status = response.get("status_code", status_code)
        responses.append(int(response_status))
        last_status = response_status
        if mode == "redress" and response_status >= 400:
            raise DemoError(f"proxy call failed with status {response_status}")
    response_status = last_status if last_status is not None else 0
    success_count = sum(1 for code in responses if code < 400)
    _set_demo_phase(ctx, "retry-after", mode, run_id, "inject", active=False)
    expected = "Expected redress events: retry -> success"
    if mode == "naive":
        expected = "Expected behavior: repeated 429 without honoring Retry-After"
    summary = [
        "Downstream profile: rate_limit_window (Retry-After=7s)",
        f"Proxy calls: {count} (success={success_count})",
        f"Last status: {response_status}",
        expected,
    ]
    links = [f"{ctx.proxy_url}/proxy/call"]
    grafana = [
        f"Filters: scenario=retry-after, mode={mode}",
        "Dashboard: RRLab Tour -> Success Rate by Mode",
        "Dashboard: RRLab Decisions -> Retries by Class",
    ]
    report = reporter.finish(success=success_count == count)
    _record_demo_summary(ctx, "retry-after", mode, run_id, reporter.summary)
    return DemoResult(
        name="retry-after",
        mode=mode,
        summary=summary,
        report=report,
        links=links,
        grafana=grafana,
    )


def demo_defer(ctx: DemoContext, *, mode: str, run_id: str) -> DemoResult:
    reporter = ReportTracker.start(
        scenario="defer",
        mode=mode,
        service="worker",
        metrics_url=DEFAULT_WORKER_METRICS_URL,
        run_id=run_id,
    )
    _status("Ensuring worker is running (sleep_mode=defer)")
    ensure_worker_running(sleep_mode="defer")
    _set_demo_phase(ctx, "defer", mode, run_id, "setup", active=True)
    _status("Setting downstream profile: fail_first_n_then_ok (fail_first_n=2)")
    set_profile(ctx, {"name": "fail_first_n_then_ok", "fail_first_n": 2})
    _status("Ingesting event via dispatcher")
    event_id = ingest_event(ctx, {"demo": "defer"}, run_id=run_id)
    _set_demo_phase(ctx, "defer", mode, run_id, "setup", active=False)

    _set_demo_phase(ctx, "defer", mode, run_id, "inject", active=True)
    _status(f"Event id: {event_id}")
    _status("Waiting for event to finish")
    event = wait_for_status(ctx, event_id, {"DELIVERED", "FAILED"}, progress=True)
    _set_demo_phase(ctx, "defer", mode, run_id, "inject", active=False)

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
        "Filters: scenario=defer, mode=redress",
        "Dashboard: RRLab Worker / Queue -> Queue Depth by Status",
        "Dashboard: RRLab Decisions -> Decisions Over Time",
    ]
    report = reporter.finish(
        success=event.get("status") == "DELIVERED",
        attempts=event.get("attempt_count"),
    )
    _record_demo_summary(ctx, "defer", mode, run_id, reporter.summary)
    return DemoResult(
        name="defer",
        mode=mode,
        summary=summary,
        report=report,
        links=links,
        grafana=grafana,
    )


def demo_defer_crashproof(ctx: DemoContext, *, mode: str, run_id: str) -> DemoResult:
    reporter = ReportTracker.start(
        scenario="defer-crashproof",
        mode=mode,
        service="worker",
        metrics_url=DEFAULT_WORKER_METRICS_URL,
        run_id=run_id,
    )
    _set_demo_phase(ctx, "defer-crashproof", mode, run_id, "setup", active=True)
    _status("Setting downstream profile: rate_limit (Retry-After=7s)")
    set_profile(
        ctx,
        {
            "name": "rate_limit",
            "retry_after_mode": "seconds",
            "retry_after_seconds": 7,
        },
    )
    if mode == "naive":
        _status("Restarting worker in inline sleep mode")
        restart_worker_sleep_mode(sleep_mode="inline", lease_seconds=3)
    else:
        _status("Restarting worker in defer sleep mode")
        restart_worker_sleep_mode(sleep_mode="defer")
    _status("Ingesting event via dispatcher")
    event_id = ingest_event(ctx, {"demo": "defer-crashproof"}, run_id=run_id)
    _set_demo_phase(ctx, "defer-crashproof", mode, run_id, "setup", active=False)

    _set_demo_phase(ctx, "defer-crashproof", mode, run_id, "inject", active=True)
    _status(f"Event id: {event_id}")
    if mode == "naive":
        _status("Waiting for first attempt")
        wait_for_attempts_count(ctx, event_id, min_count=1, progress=True)
        _status("Killing worker (SIGKILL)")
        docker_compose(["kill", "-s", "SIGKILL", "worker"])
        lease_expires_at = get_event(ctx, event_id).get("lease_expires_at")
        if lease_expires_at:
            _status(f"Waiting for lease expiry ({lease_expires_at})")
            wait_until_after(lease_expires_at, slop_s=1.0)
        _status("Starting worker")
        docker_compose(["up", "-d", "worker"])
        _set_demo_phase(ctx, "defer-crashproof", mode, run_id, "recover", active=True)
        _status("Waiting for second attempt")
        wait_for_attempts_count(ctx, event_id, min_count=2, progress=True)
        _status("Switching downstream to ok")
        set_profile(ctx, {"name": "ok"})
        _status("Waiting for delivery")
        delivered = wait_for_status(ctx, event_id, {"DELIVERED", "FAILED"}, progress=True)
        _set_demo_phase(ctx, "defer-crashproof", mode, run_id, "recover", active=False)
    else:
        _status("Waiting for event to reach SCHEDULED")
        scheduled = wait_for_scheduled(ctx, event_id, progress=True)
        attempt_count = scheduled.get("attempt_count")
        attempts_before = len(get_attempts(ctx, event_id))

        _status("Killing worker (SIGKILL)")
        docker_compose(["kill", "-s", "SIGKILL", "worker"])
        next_attempt_at = scheduled.get("next_attempt_at")
        if not next_attempt_at:
            raise DemoError("missing next_attempt_at for scheduled event")
        _status(f"Waiting until after next_attempt_at ({next_attempt_at})")
        wait_until_after(next_attempt_at, slop_s=1.0)

        still_scheduled = get_event(ctx, event_id)
        attempts_after = len(get_attempts(ctx, event_id))
        if still_scheduled.get("status") != "SCHEDULED":
            raise DemoError("event changed state while worker stopped")
        if still_scheduled.get("attempt_count") != attempt_count:
            raise DemoError("attempt_count changed while worker stopped")
        if attempts_after != attempts_before:
            raise DemoError("attempt list changed while worker stopped")

        _status("Switching downstream to ok")
        set_profile(ctx, {"name": "ok"})
        _status("Starting worker")
        docker_compose(["up", "-d", "worker"])
        _set_demo_phase(ctx, "defer-crashproof", mode, run_id, "recover", active=True)
        _status("Waiting for delivery")
        delivered = wait_for_status(ctx, event_id, {"DELIVERED", "FAILED"}, progress=True)
        _set_demo_phase(ctx, "defer-crashproof", mode, run_id, "recover", active=False)

    summary = [
        "Downstream profile: rate_limit (Retry-After=7s) -> ok",
        f"Final status: {delivered.get('status')}",
        f"Attempts: {delivered.get('attempt_count')}",
    ]
    _set_demo_phase(ctx, "defer-crashproof", mode, run_id, "inject", active=False)
    if mode == "naive":
        summary.append("Naive: retry timing follows lease expiry (sleep lost on crash)")
    else:
        summary.append("Redress: next_attempt_at persisted; worker waits for schedule")
    links = [
        f"{ctx.dispatcher_url}/events/{event_id}",
        f"{ctx.dispatcher_url}/events/{event_id}/timeline",
    ]
    grafana = [
        f"Filters: scenario=defer-crashproof, mode={mode}",
        "Dashboard: RRLab Worker / Queue -> Due vs Scheduled",
        "Dashboard: RRLab Decisions -> Sleep p50/p95 by Class",
    ]
    report = reporter.finish(
        success=delivered.get("status") == "DELIVERED",
        attempts=delivered.get("attempt_count"),
    )
    _record_demo_summary(ctx, "defer-crashproof", mode, run_id, reporter.summary)
    return DemoResult(
        name="defer-crashproof",
        mode=mode,
        summary=summary,
        report=report,
        links=links,
        grafana=grafana,
    )


def demo_breaker(
    ctx: DemoContext,
    *,
    mode: str,
    count: int = DEFAULT_BREAKER_COUNT,
    run_id: str,
) -> DemoResult:
    reporter = ReportTracker.start(
        scenario="breaker",
        mode=mode,
        service="proxy-api",
        metrics_url=f"{ctx.proxy_url}/metrics",
        run_id=run_id,
    )
    if count < 1:
        raise DemoError("count must be >= 1")
    _set_demo_phase(ctx, "breaker", mode, run_id, "setup", active=True)
    _status("Setting downstream profile: fail_first_n_then_ok (fail_first_n=1000)")
    set_profile(ctx, {"name": "fail_first_n_then_ok", "fail_first_n": 1000})
    _set_demo_phase(ctx, "breaker", mode, run_id, "setup", active=False)
    links = []
    summary = ["Downstream profile: fail_first_n_then_ok (fail_first_n=1000) -> ok"]
    if mode == "naive":
        _set_demo_phase(ctx, "breaker", mode, run_id, "inject", active=True)
        _status("Running naive breaker calls")
        counts = {"success": 0, "failed": 0}
        for _ in range(count):
            status_code, response = http.post_json_allow_error(
                f"{ctx.proxy_url}/proxy/call",
                {
                    "mode": "naive",
                    "scenario": "breaker",
                    "run_id": run_id,
                    "payload": {"demo": "breaker", "run_id": run_id},
                },
            )
            if not isinstance(response, dict):
                raise DemoError("proxy call returned unexpected payload")
            response_status = response.get("status_code", status_code)
            if response_status < 400:
                counts["success"] += 1
            else:
                counts["failed"] += 1
        summary.append(f"Naive summary: {counts}")
        _set_demo_phase(ctx, "breaker", mode, run_id, "inject", active=False)
    else:
        _set_demo_phase(ctx, "breaker", mode, run_id, "inject", active=True)
        _status("Running worker breaker demo")
        worker_demo = http.post_json(
            f"{ctx.dispatcher_url}/admin/demo/breaker",
            {"count": 5, "fail_first_n": 1000, "run_id": run_id},
        )
        if not isinstance(worker_demo, dict):
            raise DemoError("dispatcher breaker demo returned unexpected payload")
        _status("Running proxy breaker demo")
        proxy_demo = http.post_json(
            f"{ctx.proxy_url}/proxy/demo/breaker",
            {
                "calls": count,
                "fail_first_n": 1000,
                "run_id": run_id,
                "payload": {"demo": "breaker", "run_id": run_id},
            },
        )
        if not isinstance(proxy_demo, dict):
            raise DemoError("proxy breaker demo returned unexpected payload")
        summary.append(f"Proxy breaker summary: {proxy_demo.get('summary')}")

        events = worker_demo.get("events", [])
        if isinstance(events, list):
            for event_id in events:
                links.append(f"{ctx.dispatcher_url}/events/{event_id}")
                links.append(f"{ctx.dispatcher_url}/events/{event_id}/timeline")
        _set_demo_phase(ctx, "breaker", mode, run_id, "inject", active=False)

    _set_demo_phase(ctx, "breaker", mode, run_id, "recover", active=True)
    _status("Switching downstream to ok")
    set_profile(ctx, {"name": "ok"})
    sleep(ctx.breaker_recovery_timeout_s + 1.0)
    with httpx.Client(timeout=5.0) as client:
        probe_response = client.post(
            f"{ctx.proxy_url}/proxy/call",
            json={
                "mode": "redress",
                "scenario": "breaker",
                "run_id": run_id,
                "payload": {"demo": "breaker-recovery", "run_id": run_id},
            },
        )
    try:
        probe_payload = probe_response.json()
    except ValueError:
        probe_payload = {}
    if not isinstance(probe_payload, dict):
        probe_payload = {}
    probe_status = probe_payload.get("status_code", probe_response.status_code)

    summary.append(f"Recovery probe status: {probe_status}")
    _set_demo_phase(ctx, "breaker", mode, run_id, "recover", active=False)
    grafana = [
        f"Filters: mode={mode} (RRLab Breaker dashboard is fixed to scenario=breaker)",
        "Dashboard: RRLab Breaker -> Downstream Call Rate",
        "Dashboard: RRLab Breaker -> Breaker Reject Rate",
        "Dashboard: RRLab Breaker -> Breaker Lifecycle Events",
    ]
    report = reporter.finish(success=probe_status < 400)
    _record_demo_summary(ctx, "breaker", mode, run_id, reporter.summary)
    return DemoResult(
        name="breaker",
        mode=mode,
        summary=summary,
        report=report,
        links=links,
        grafana=grafana,
    )


def demo_abort(ctx: DemoContext, *, mode: str, run_id: str) -> DemoResult:
    reporter = ReportTracker.start(
        scenario="abort",
        mode=mode,
        service="worker",
        metrics_url=DEFAULT_WORKER_METRICS_URL,
        run_id=run_id,
    )
    _status("Ensuring worker is running (sleep_mode=defer)")
    ensure_worker_running(sleep_mode="defer")
    _set_demo_phase(ctx, "abort", mode, run_id, "setup", active=True)
    _status("Setting downstream profile: fail_first_n_then_ok (fail_first_n=1000)")
    set_profile(ctx, {"name": "fail_first_n_then_ok", "fail_first_n": 1000})
    _set_demo_phase(ctx, "abort", mode, run_id, "setup", active=False)
    _set_demo_phase(ctx, "abort", mode, run_id, "inject", active=True)
    _status("Ingesting events via dispatcher")
    event_ids = [ingest_event(ctx, {"demo": "abort", "n": idx}, run_id=run_id) for idx in range(5)]
    _status("Waiting for worker to acquire leases")
    wait_for_any_lease(ctx, event_ids, progress=True)
    _set_demo_phase(ctx, "abort", mode, run_id, "inject", active=False)
    _set_demo_phase(ctx, "abort", mode, run_id, "recover", active=True)
    _status("Sending SIGTERM to worker")
    docker_compose(["kill", "-s", "SIGTERM", "worker"])
    _status("Waiting for leases to release")
    wait_for_leases_released(ctx, event_ids, progress=True)
    _status("Restarting worker")
    docker_compose(["start", "worker"])
    _set_demo_phase(ctx, "abort", mode, run_id, "recover", active=False)

    links = [f"{ctx.dispatcher_url}/events/{event_id}" for event_id in event_ids]
    summary = [
        "Downstream profile: fail_first_n_then_ok (fail_first_n=1000)",
        "Sent SIGTERM to worker and verified leases released",
        "Worker restarted",
    ]
    grafana = [
        "Filters: scenario=abort, mode=redress",
        "Dashboard: RRLab Worker / Queue -> Leases Expiring / Stuck",
        "Dashboard: RRLab Decisions -> Decisions Over Time",
    ]
    report = reporter.finish(success=True)
    _record_demo_summary(ctx, "abort", mode, run_id, reporter.summary)
    return DemoResult(
        name="abort",
        mode=mode,
        summary=summary,
        report=report,
        links=links,
        grafana=grafana,
    )


def demo_timeline(ctx: DemoContext, *, mode: str, run_id: str) -> DemoResult:
    reporter = ReportTracker.start(
        scenario="timeline",
        mode=mode,
        service="worker",
        metrics_url=DEFAULT_WORKER_METRICS_URL,
        run_id=run_id,
    )
    _status("Ensuring worker is running (sleep_mode=defer)")
    ensure_worker_running(sleep_mode="defer")
    _set_demo_phase(ctx, "timeline", mode, run_id, "setup", active=True)
    _status("Setting downstream profile: fail_first_n_then_ok (fail_first_n=1)")
    set_profile(ctx, {"name": "fail_first_n_then_ok", "fail_first_n": 1})
    _status("Ingesting event via dispatcher")
    event_id = ingest_event(ctx, {"demo": "timeline"}, run_id=run_id)
    _set_demo_phase(ctx, "timeline", mode, run_id, "setup", active=False)
    _set_demo_phase(ctx, "timeline", mode, run_id, "inject", active=True)
    _status(f"Event id: {event_id}")
    _status("Waiting for event to finish")
    event = wait_for_status(ctx, event_id, {"DELIVERED", "FAILED"}, progress=True)
    _set_demo_phase(ctx, "timeline", mode, run_id, "inject", active=False)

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
        "Filters: scenario=timeline, mode=redress",
        "Dashboard: RRLab Worker / Queue -> Delivered vs Failed",
        "Dashboard: RRLab Decisions -> Retries by Class",
    ]
    report = reporter.finish(
        success=event.get("status") == "DELIVERED",
        attempts=event.get("attempt_count"),
    )
    _record_demo_summary(ctx, "timeline", mode, run_id, reporter.summary)
    return DemoResult(
        name="timeline",
        mode=mode,
        summary=summary,
        report=report,
        links=links,
        grafana=grafana,
    )


def demo_load(ctx: DemoContext, *, seconds: int, rps: int, mode: str, run_id: str) -> DemoResult:
    reporter = ReportTracker.start(
        scenario="load",
        mode=mode,
        service="proxy-api",
        metrics_url=f"{ctx.proxy_url}/metrics",
        run_id=run_id,
    )
    _set_demo_phase(ctx, "load", mode, run_id, "inject", active=True)
    _status("Setting downstream profile: ok")
    set_profile(ctx, {"name": "ok"})
    _status(f"Sending load for {seconds}s at {rps} rps")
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
                json={
                    "mode": "redress",
                    "scenario": "load",
                    "run_id": run_id,
                    "payload": {"demo": "load", "run_id": run_id},
                },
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
    _set_demo_phase(ctx, "load", mode, run_id, "inject", active=False)
    links = [f"{ctx.proxy_url}/proxy/call"]
    grafana = [
        "Filters: scenario=load, mode=redress",
        "Dashboard: RRLab Proxy API -> Proxy Request Rate",
        "Dashboard: RRLab Proxy API -> Proxy Latency p50/p95",
    ]
    report = reporter.finish(success=counts["failed"] == 0)
    _record_demo_summary(ctx, "load", mode, run_id, reporter.summary)
    return DemoResult(
        name="load",
        mode=mode,
        summary=summary,
        report=report,
        links=links,
        grafana=grafana,
    )


def run_demo(name: str, ctx: DemoContext, args) -> DemoResult:
    mode = args.mode
    allowed = SUPPORTED_MODES.get(name)
    if allowed is None:
        raise DemoError(f"unknown demo: {name}")
    if mode not in allowed:
        raise DemoError(f"mode '{mode}' not supported for {name}")
    if mode == "compare":
        redress = _run_demo_once(name, ctx, args, mode="redress")
        try:
            naive = _run_demo_once(name, ctx, args, mode="naive")
        except (DemoError, http.HttpError) as exc:
            naive = DemoResult(
                name=name,
                mode="naive",
                summary=[f"error: {exc}"],
                report=["success: false"],
                links=[],
                grafana=[],
            )
        return _merge_compare(name, redress, naive)
    return _run_demo_once(name, ctx, args, mode=mode)


def _run_demo_once(name: str, ctx: DemoContext, args, *, mode: str) -> DemoResult:
    run_id = _new_run_id(name, mode)
    _set_demo_active(ctx, name, mode, run_id, active=True)
    try:
        if name == "retry-after":
            return demo_retry_after(ctx, mode=mode, count=args.count, run_id=run_id)
        if name == "defer":
            return demo_defer(ctx, mode=mode, run_id=run_id)
        if name == "defer-crashproof":
            return demo_defer_crashproof(ctx, mode=mode, run_id=run_id)
        if name == "breaker":
            return demo_breaker(ctx, mode=mode, count=args.count, run_id=run_id)
        if name == "abort":
            return demo_abort(ctx, mode=mode, run_id=run_id)
        if name == "timeline":
            return demo_timeline(ctx, mode=mode, run_id=run_id)
        if name == "load":
            return demo_load(ctx, seconds=args.seconds, rps=args.rps, mode=mode, run_id=run_id)
        raise DemoError(f"unknown demo: {name}")
    finally:
        _set_demo_active(ctx, name, mode, run_id, active=False)
        _clear_demo_phases(ctx, name, mode, run_id)


def _merge_compare(name: str, redress: DemoResult, naive: DemoResult) -> DemoResult:
    summary = []
    for line in redress.summary:
        summary.append(f"[redress] {line}")
    for line in naive.summary:
        summary.append(f"[naive] {line}")
    report = []
    for line in redress.report:
        report.append(f"[redress] {line}")
    for line in naive.report:
        report.append(f"[naive] {line}")
    links = list(dict.fromkeys(redress.links + naive.links))
    grafana = list(dict.fromkeys(redress.grafana + naive.grafana))
    return DemoResult(
        name=name,
        mode="compare",
        summary=summary,
        report=report,
        links=links,
        grafana=grafana,
    )


def _set_demo_active(ctx: DemoContext, name: str, mode: str, run_id: str, *, active: bool) -> None:
    endpoint = "start" if active else "stop"
    try:
        http.post_json_allow_error(
            f"{ctx.dispatcher_url}/admin/demo/{endpoint}",
            {"demo": name, "mode": mode, "run_id": run_id},
        )
    except http.HttpError:
        return


def _set_demo_phase(
    ctx: DemoContext, name: str, mode: str, run_id: str, phase: str, *, active: bool
) -> None:
    try:
        http.post_json_allow_error(
            f"{ctx.dispatcher_url}/admin/demo/phase",
            {"demo": name, "mode": mode, "run_id": run_id, "phase": phase, "active": active},
        )
    except http.HttpError:
        return


def _clear_demo_phases(ctx: DemoContext, name: str, mode: str, run_id: str) -> None:
    for phase in ("setup", "inject", "recover"):
        _set_demo_phase(ctx, name, mode, run_id, phase, active=False)


def _record_demo_summary(
    ctx: DemoContext,
    name: str,
    mode: str,
    run_id: str,
    summary: DemoSummary | None,
) -> None:
    if summary is None:
        return
    payload = {
        "demo": name,
        "mode": mode,
        "run_id": run_id,
        "success_count": summary.success_count,
        "downstream_calls": summary.downstream_calls,
        "downstream_429": summary.downstream_429,
        "retries": summary.retries,
        "circuit_rejects": summary.circuit_rejects,
        "duration_s": summary.duration_s,
    }
    try:
        http.post_json_allow_error(f"{ctx.dispatcher_url}/admin/demo/summary", payload)
    except http.HttpError:
        return


def _new_run_id(name: str, mode: str) -> str:
    millis = int(time.time() * 1000)
    suffix = uuid.uuid4().hex[:6]
    demo_part = name[:16]
    mode_part = mode[:8]
    return f"{demo_part}-{mode_part}-{millis}-{suffix}"


def set_profile(ctx: DemoContext, profile: dict[str, Any]) -> dict[str, Any]:
    payload = http.post_json(f"{ctx.downstream_url}/admin/profile", profile)
    if not isinstance(payload, dict):
        raise DemoError("downstream profile response was not JSON object")
    return payload


def ingest_event(ctx: DemoContext, payload: dict[str, Any], *, run_id: str | None) -> str:
    payload_with_run_id = dict(payload)
    if run_id:
        payload_with_run_id["run_id"] = run_id
    response = http.post_json(
        f"{ctx.dispatcher_url}/events",
        {
            "source": "demo",
            "destination": "default",
            "payload": payload_with_run_id,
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


def wait_for_status(
    ctx: DemoContext,
    event_id: str,
    statuses: set[str],
    *,
    progress: bool = False,
) -> dict[str, Any]:
    deadline = time.time() + ctx.poll_timeout_s
    last_status = None
    last_attempt = None
    while time.time() < deadline:
        event = get_event(ctx, event_id)
        status = event.get("status")
        attempt = event.get("attempt_count")
        if progress and (status != last_status or attempt != last_attempt):
            _status(
                "status="
                + str(status)
                + " attempt="
                + str(attempt)
                + " next_attempt_at="
                + str(event.get("next_attempt_at"))
            )
            last_status = status
            last_attempt = attempt
        if event.get("status") in statuses:
            return event
        sleep(ctx.poll_interval_s)
    raise DemoError("timed out waiting for event status")


def wait_for_scheduled(
    ctx: DemoContext, event_id: str, *, progress: bool = False
) -> dict[str, Any]:
    deadline = time.time() + ctx.poll_timeout_s
    last_status = None
    while time.time() < deadline:
        event = get_event(ctx, event_id)
        status = event.get("status")
        if progress and status != last_status:
            _status(
                "status="
                + str(status)
                + " attempt="
                + str(event.get("attempt_count"))
                + " next_attempt_at="
                + str(event.get("next_attempt_at"))
            )
            last_status = status
        if event.get("status") == "SCHEDULED" and event.get("next_attempt_at"):
            return event
        sleep(ctx.poll_interval_s)
    raise DemoError("timed out waiting for scheduled event")


def wait_for_attempts_count(
    ctx: DemoContext,
    event_id: str,
    *,
    min_count: int,
    progress: bool = False,
) -> list[dict[str, Any]]:
    deadline = time.time() + ctx.poll_timeout_s
    last_count = None
    while time.time() < deadline:
        attempts = get_attempts(ctx, event_id)
        if progress and len(attempts) != last_count:
            _status(f"attempts={len(attempts)}")
            last_count = len(attempts)
        if len(attempts) >= min_count:
            return attempts
        sleep(ctx.poll_interval_s)
    raise DemoError("timed out waiting for attempts to accumulate")


def wait_for_any_lease(ctx: DemoContext, event_ids: list[str], *, progress: bool = False) -> None:
    deadline = time.time() + ctx.poll_timeout_s
    last_count = None
    while time.time() < deadline:
        leased = 0
        for event_id in event_ids:
            event = get_event(ctx, event_id)
            if event.get("lease_owner"):
                leased += 1
        if progress and leased != last_count:
            _status(f"leases_acquired={leased}")
            last_count = leased
        if leased:
            return
        sleep(ctx.poll_interval_s)
    raise DemoError("timed out waiting for worker to acquire a lease")


def wait_for_leases_released(
    ctx: DemoContext, event_ids: list[str], *, progress: bool = False
) -> None:
    deadline = time.time() + ctx.poll_timeout_s
    last_delivering = None
    while time.time() < deadline:
        released = True
        delivering = 0
        for event_id in event_ids:
            event = get_event(ctx, event_id)
            if event.get("status") == "DELIVERING":
                released = False
                delivering += 1
            if event.get("lease_owner") is not None:
                released = False
                delivering += 1
        if progress and delivering != last_delivering:
            _status(f"leases_active={delivering}")
            last_delivering = delivering
        if released:
            return
        sleep(ctx.poll_interval_s)
    raise DemoError("timed out waiting for leases to release")


def _collect_metrics(
    metrics_url: str | None,
    service: str,
    scenario: str,
    mode: str,
    run_id: str,
) -> MetricsSnapshot | None:
    if metrics_url is None:
        return None
    try:
        payload = http.get_text(metrics_url)
    except http.HttpError:
        return None
    redress_events: dict[str, float] = {}
    downstream_calls: dict[str, float] = {}
    for name, labels, value in _iter_metrics(payload):
        if name == "rrlab_redress_events_total":
            if _match_labels(labels, service, scenario, mode, run_id):
                event = labels.get("event", "unknown")
                redress_events[event] = redress_events.get(event, 0.0) + value
        if name == "rrlab_downstream_calls_total":
            if _match_labels(labels, service, scenario, mode, run_id):
                status = labels.get("status_code", "unknown")
                downstream_calls[status] = downstream_calls.get(status, 0.0) + value
    return MetricsSnapshot(redress_events=redress_events, downstream_calls=downstream_calls)


def _iter_metrics(text: str) -> list[tuple[str, dict[str, str], float]]:
    metrics: list[tuple[str, dict[str, str], float]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if " " not in line:
            continue
        name_and_labels, value_str = line.split(None, 1)
        try:
            value = float(value_str.split()[0])
        except ValueError:
            continue
        if "{" in name_and_labels and name_and_labels.endswith("}"):
            name, label_text = name_and_labels.split("{", 1)
            labels = _parse_labels(label_text[:-1])
        else:
            name = name_and_labels
            labels = {}
        metrics.append((name, labels, value))
    return metrics


def _parse_labels(text: str) -> dict[str, str]:
    labels: dict[str, str] = {}
    if not text:
        return labels
    for item in text.split(","):
        if "=" not in item:
            continue
        key, raw_value = item.split("=", 1)
        value = raw_value.strip().strip('"')
        labels[key] = value
    return labels


def _match_labels(
    labels: dict[str, str], service: str, scenario: str, mode: str, run_id: str
) -> bool:
    if labels.get("service") != service:
        return False
    if labels.get("scenario") != scenario:
        return False
    if labels.get("mode") != mode:
        return False
    return labels.get("run_id") == run_id


def _delta_counts(start: dict[str, float], end: dict[str, float]) -> tuple[dict[str, float], bool]:
    delta: dict[str, float] = {}
    reset = False
    for key in set(start) | set(end):
        start_value = start.get(key, 0.0)
        end_value = end.get(key, 0.0)
        if end_value < start_value:
            reset = True
            delta[key] = end_value
        else:
            delta[key] = end_value - start_value
    return delta, reset


def _summarize_downstream_calls(calls: dict[str, float]) -> str:
    buckets = {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "exception": 0, "other": 0}
    for status, count in calls.items():
        if status == "exception":
            buckets["exception"] += int(count)
            continue
        if not status.isdigit():
            buckets["other"] += int(count)
            continue
        code = int(status)
        if 200 <= code < 300:
            buckets["2xx"] += int(count)
        elif 300 <= code < 400:
            buckets["3xx"] += int(count)
        elif 400 <= code < 500:
            buckets["4xx"] += int(count)
        elif 500 <= code < 600:
            buckets["5xx"] += int(count)
        else:
            buckets["other"] += int(count)
    parts = [f"{name}={value}" for name, value in buckets.items() if value]
    return " ".join(parts)


def _summarize_decisions(events: dict[str, float]) -> str:
    keys = [
        "retry",
        "scheduled",
        "success",
        "aborted",
        "circuit_opened",
        "circuit_rejected",
        "circuit_closed",
    ]
    parts = []
    for key in keys:
        count = int(events.get(key, 0.0))
        if count:
            parts.append(f"{key}={count}")
    return " ".join(parts)


def _count_successes(calls: dict[str, float]) -> float:
    total = 0.0
    for status, count in calls.items():
        if _is_success_status(status):
            total += count
    return total


def _is_success_status(status: str) -> bool:
    try:
        code = int(status)
    except ValueError:
        return False
    return 200 <= code < 400


def wait_until_after(timestamp: str, *, slop_s: float) -> None:
    dt = datetime.fromisoformat(timestamp)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    wait_s = (dt - datetime.now(timezone.utc)).total_seconds() + slop_s
    if wait_s > 0:
        sleep(wait_s)


def restart_worker_sleep_mode(*, sleep_mode: str, lease_seconds: int | None = None) -> None:
    env = {"RRLAB_WORKER_SLEEP_MODE": sleep_mode}
    if lease_seconds is not None:
        env["RRLAB_WORKER_LEASE_SECONDS"] = str(lease_seconds)
    docker_compose(["up", "-d", "--build", "worker"], env=env)


def ensure_worker_running(
    *, sleep_mode: str | None = None, lease_seconds: int | None = None
) -> None:
    env: dict[str, str] = {}
    if sleep_mode is not None:
        env["RRLAB_WORKER_SLEEP_MODE"] = sleep_mode
    if lease_seconds is not None:
        env["RRLAB_WORKER_LEASE_SECONDS"] = str(lease_seconds)
    if env:
        docker_compose(["up", "-d", "worker"], env=env)
    else:
        docker_compose(["up", "-d", "worker"])


def docker_compose(args: list[str], *, env: dict[str, str] | None = None) -> None:
    env_vars = os.environ.copy()
    if env:
        env_vars.update(env)
    try:
        subprocess.run(["docker", "compose", *args], check=True, env=env_vars)
    except FileNotFoundError as exc:
        raise DemoError("docker CLI not found") from exc
    except subprocess.CalledProcessError as exc:
        raise DemoError(f"docker compose failed: {exc}") from exc
