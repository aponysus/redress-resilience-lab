# Grafana dashboards

These dashboards are provisioned from `infra/local/grafana/dashboards/`.

## Variables

Most dashboards include template variables:
- `scenario`
- `mode`
- `service`

Set them to the active demo (for example, `scenario=retry-after`, `mode=redress|naive`).
The CLI report now prints a `run_id`, and the Tour dashboard scopes to the latest run
per mode using that `run_id`.

## RRLab Tour

Focus: run-scoped scoreboard for demo outcomes.

Panels include:
- Demo Runs + Demo Phases (latest run per mode)
- Success count, downstream calls, calls per success, and 429s per success (latest run)
- Retries and breaker rejects (latest run)
- Downstream call rate, failure rate, breaker reject rate, and proxy latency p95
- Sleep p95 and 429 rate

Optional annotations:
- `rrlab_demo_active` is provisioned as the “Demo Runs” annotation (filter by demo/mode).

Tour notes:
- Select a single scenario for honest stats.
- Breaker now has a dedicated dashboard; it is excluded from the Tour scenario list.

## RRLab Breaker

Focus: circuit-breaker protection, fail-fast behavior, and recovery.

Panels include:
- Latest-run stats: downstream calls, retries, breaker rejects, and run duration
- Downstream call and failure rates
- Breaker reject rate and lifecycle events
- Proxy latency p50/p95

## RRLab Decisions

Focus: redress decision breakdown.

Panels include:
- Decisions over time (retry, scheduled, success, aborted)
- Retries by class
- Sleep p50/p95 by class
- Stop reasons
- Breaker lifecycle

## RRLab Overview

Focus: high-level redress behavior across services.

Panels include:
- Redress events by service/event
- Terminal stop reasons
- Retries by class
- Sleep p50/p95 by class
- Breaker events

## RRLab Worker / Queue

Focus: durable delivery, queue status, and leases.

Panels include:
- Queue depth by status
- Due vs scheduled
- Delivered vs failed (10m)
- Delivery latency p50/p95
- Leases expiring / stuck

## RRLab Proxy API

Focus: request-path performance and retries.

Panels include:
- Proxy request rate
- Proxy latency p50/p95
- Proxy redress retries

## RRLab Smoke

Focus: quick sanity check of HTTP traffic.
