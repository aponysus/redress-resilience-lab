Below is what I’d build as a “best possible” showcase repo for **redress v1.1.0**: architecture, workflow, demos, dashboards, and an implementation plan.

It’s intentionally designed so people can’t miss the point: **redress is doing the hard parts** (classification → per-class strategies → breaker → durable deferral → structured outcomes → stable observability). ([Aponysus][1])

---

# Repo concept

## Repo name

* `redress-resilience-lab`

## One-line pitch

A small but real “delivery platform” + “proxy API”, both protected by redress, with a deterministic chaos downstream and a full observability stack.

## What it showcases (explicitly)

Everything that v1.1.0 made worth building a lab for: unified `Policy/Retry`, circuit breaker integration, result-based retries, `execute()` outcomes (`RetryOutcome`), sleep handlers (`SleepDecision`) for durable deferral, attempt lifecycle hooks, cooperative abort, stable `EventName/StopReason` observability contract, and OTEL hooks. ([Aponysus][1])

---

# Architecture

## High-level diagram

```
                      ┌──────────────────────────┐
                      │  scenario-runner (CLI)   │
                      │  - sets chaos profiles   │
                      │  - generates traffic     │
                      │  - kills/restarts worker │
                      └───────────┬──────────────┘
                                  │
                                  ▼
┌─────────────────────┐   ┌─────────────────────┐       ┌─────────────────────┐
│ proxy-api (FastAPI) │   │ dispatcher-api      │       │ downstream-sim       │
│ request-path demo   │   │ durable ingest/admin│       │ deterministic chaos  │
│ Policy.call()       │   │ writes "events"     │       │ 429/5xx/timeout/etc  │
└─────────┬───────────┘   └─────────┬───────────┘       └─────────┬───────────┘
          │                         │                             │
          │ httpx                   │                             │
          ▼                         ▼                             ▼
     ┌───────────┐            ┌───────────┐                 ┌───────────┐
     │  redress   │           │ Postgres  │                 │  redress   │
     │ Policy/Retry│          │ outbox+   │                 │ result+exc │
     │ breaker     │          │ attempts  │                 │ classifiers│
     └───────────┘            └───────────┘                 └───────────┘
                                  ▲
                                  │
                            ┌─────┴─────┐
                            │ worker    │
                            │ durable   │
                            │ delivery  │
                            │ Policy.execute + SleepDecision.DEFER
                            └───────────┘

Observability (all docker-compose):
- Prometheus scrapes /metrics
- Grafana dashboards
- OTEL Collector → Tempo (traces)
```

## Services (and why each exists)

### 1) downstream-sim (the “truth machine”)

A tiny HTTP server that can be *told* to misbehave in deterministic ways:

* `429` with `Retry-After` (seconds + http-date)
* `5xx` bursts (“fail first N requests then succeed”)
* slow responses / timeouts
* connection drops
* `401/403` auth/perms (non-retryable)
* “unknown” weirdness (random close, malformed)

**Why**: You need deterministic failures to prove retries + breaker + deferral. Otherwise it’s just vibes.

### 2) proxy-api (request-path showcase)

A FastAPI service that calls downstream-sim using:

* `Policy(...).call(...)` for normal request-path retries
* `result_classifier` for HTTP responses (don’t raise for non-2xx)
* `retry_after_or(...)` for Retry-After semantics
* `CircuitBreaker` fail-fast when the downstream is in a bad state ([Aponysus][2])

This directly mirrors redress reference flows around HTTP downstream calls and per-operation contexts. ([Aponysus][3])

### 3) dispatcher-api (durable ingest + admin)

A “real” useful app: a webhook/notification/event delivery platform.

* `POST /events` to ingest a delivery request
* `GET /events/{id}` status
* `GET /events/{id}/attempts` and/or `/timeline`
* `POST /events/{id}/requeue` (admin)
* `POST /destinations` (optional: configure multiple targets)

**Why**: it makes DEFER meaningful (you can’t “sleep” a queue without blocking or losing durability).

### 4) worker (the v1.1.0 killer demo)

The worker claims due events from Postgres and attempts delivery with redress:

* uses `Policy.execute(...)` to get a structured `RetryOutcome` without parsing hooks ([Aponysus][4])
* uses a **sleep handler** returning `SleepDecision.DEFER` to persist `next_attempt_at` and exit without blocking ([Aponysus][2])
* uses `abort_if` for graceful shutdown/drain behavior ([Aponysus][2])
* uses attempt lifecycle hooks to persist attempt records on every attempt ([Aponysus][2])
* uses a `CircuitBreaker` per destination to show breaker events + rejects ([Aponysus][5])

### 5) observability stack

* Prometheus + Grafana
* OTEL collector + Tempo
* (Optional) Loki for logs

Redress has a stable observability contract: event names, stop reasons, tags, and semantics like attempt numbering, “cause=result”, and breaker events having `attempt=0`. ([Aponysus][5])

---

# Data model (Postgres)

You want two levels of persistence:

1. **Event**: the durable unit of work (“deliver this payload to this destination”)
2. **Attempt**: the audit trail (“what happened each attempt?”)

## `events` table (outbox / delivery job)

Fields (suggested):

* `id` (UUID)
* `destination_id` (FK)
* `payload` (jsonb)
* `status` enum: `PENDING | DELIVERING | SCHEDULED | DELIVERED | FAILED`
* `created_at`, `updated_at`
* `available_at` (when it becomes eligible; default now)
* `next_attempt_at` (nullable; used for scheduling)
* `attempt_count` (int)
* `last_http_status` (nullable)
* `terminal_stop_reason` (nullable; only when FAILED)
* `terminal_error_class` (nullable; redress ErrorClass.name if available)
* leasing:

  * `lease_owner` (string)
  * `lease_expires_at` (timestamp)

Indexes:

* `(status, next_attempt_at)`
* `(lease_expires_at)`
* `(destination_id, status)`

## `attempts` table

Fields:

* `id` (uuid)
* `event_id` (fk)
* `attempt` (int, 1-based)
* `started_at`, `ended_at`
* `duration_ms`
* `redress_event` (EventName string; e.g. `retry`, `scheduled`, `success`, `permanent_fail`, etc.) ([Aponysus][5])
* `error_class` (ErrorClass.name or null)
* `stop_reason` (StopReason string or null; terminal only) ([Aponysus][5])
* `cause` (`exception|result`, optional) ([Aponysus][5])
* `sleep_s` (float; for retry/scheduled)
* `http_status` (nullable)
* `exception_type` (nullable; keep low-card)
* `summary` (nullable, short)

This makes the “timeline” demo trivial: you can render attempt history from DB, and you can compare it to `RetryOutcome.timeline` when enabled. ([Aponysus][4])

---

# Redress integration patterns (the important bits)

## A) Request-path pattern (proxy-api)

### Policy config

* `classifier`: `http_retry_after_classifier` (or your own strict HTTP classifier)
* `result_classifier`: maps `httpx.Response` status to `ErrorClass`/`Classification`/None
* `strategy`: `retry_after_or(decorrelated_jitter(...))` so Retry-After wins when present ([Aponysus][2])
* `circuit_breaker`: enabled (demo needs it) ([Aponysus][2])
* Use `policy.context(operation="proxy.rate_limit")` so dashboards split cleanly by call site. ([Aponysus][3])

### Why `.call()` here

In a request path you often *do* want to actually wait a little (short deadline) and return a final response quickly.

## B) Worker pattern (durable deferral showcase)

### The key: sleep handler does the durable scheduling

Redress explicitly supports deferring retries via a sleep handler that persists timing and returns `SleepDecision.DEFER`. ([Aponysus][2])

**Design rule:** if a retry is going to be deferred, persistence must happen *inside* the sleep function, not “after execute returns”.

Why:

* it makes the system crash-proof between “decision made” and “DB updated”.

### Worker uses `execute()`

`execute()` returns `RetryOutcome` with:

* `stop_reason`
* `next_sleep_s` when deferred via sleep handler
* optional `timeline` if capture enabled ([Aponysus][4])

### Attempt lifecycle hooks for durable attempt logs

Use `on_attempt_start`/`on_attempt_end` to record per-attempt data (start time, decision, sleep_s, class, etc.) ([Aponysus][1])

This makes your dashboards and admin UI reflect reality even if a process dies mid-run.

### Cooperative abort (shutdown)

Worker loops should use `abort_if` so shutdown doesn’t turn into “half attempts” and messy state. ([Aponysus][2])

---

# Workflow (developer + user)

## Local (docker-only, by design)

* `make up`
  Starts: postgres, downstream-sim, proxy-api, dispatcher-api, worker, prometheus, grafana, otel-collector, tempo.
* `make demo <name>`
  Runs scenario-runner to:

  1. set downstream chaos profile
  2. generate traffic
  3. optionally kill/restart worker
  4. print “what to look at” notes

## URLs (standardize these)

* Grafana: `http://localhost:3000`
* Prometheus: `http://localhost:9090`
* Tempo (via Grafana data source)
* dispatcher-api: `http://localhost:8080`
* proxy-api: `http://localhost:8081`
* downstream-sim: `http://localhost:8082`

## “Golden path” for first-time users

1. `make up`
2. `make demo retry-after`
3. `make demo defer-crashproof`
4. `make demo breaker`

Those three are the “holy trinity” for selling redress v1.1.0.

---

# Demo suite (the set I’d ship)

Each demo should be:

* deterministic
* short
* leaves behind evidence in Grafana + traces
* maps to one redress feature set

## Demo 1: HTTP Retry-After (result-based retries + Classification context)

**Command:** `make demo retry-after`
**Flow:** proxy-api → downstream-sim `/rate` returns 429 with Retry-After then success
**Shows:**

* `result_classifier`
* `Classification.retry_after_s`
* `retry_after_or(...)` ([Aponysus][2])
  **Expected events:** `retry` then `success` ([Aponysus][5])
  **Dash focus:** sleep histogram + retries by class (`RATE_LIMIT`)

## Demo 2: Durable DEFER scheduling (sleep handler)

**Command:** `make demo defer`
**Flow:** dispatcher-api ingests event → worker attempts → downstream-sim fails → redress schedules and calls sleep handler → sleep handler writes `next_attempt_at` and returns `SleepDecision.DEFER` ([Aponysus][2])
**Expected events:** `scheduled` (not “retry”) for deferred work ([Aponysus][5])
**Dash focus:** scheduled count and next-attempt distribution

## Demo 3: Crash-proof deferral (the money demo)

**Command:** `make demo defer-crashproof`
**Flow:**

1. ingest event that will schedule a retry for ~30s
2. immediately SIGKILL the worker container
3. restart worker
4. prove **no immediate retry** occurs before `next_attempt_at`

This is the one that makes people go: “oh, DEFER is actually a feature, not an abstraction”.

## Demo 4: Circuit breaker lifecycle (open → reject → half-open → close)

**Command:** `make demo breaker`
**Flow:** downstream-sim configured to fail hard; worker or proxy trips breaker
**Shows:** breaker events (`circuit_opened`, `circuit_rejected`, `circuit_half_open`, `circuit_closed`) ([Aponysus][5])
**Dash focus:** breaker events + rejects vs attempts

## Demo 5: Cooperative abort (shutdown/drain)

**Command:** `make demo abort`
**Flow:** ingest an event that will take multiple attempts; then signal worker shutdown
**Shows:** `abort_if`, `AbortRetryError`, `aborted` event, and clean release of leases ([Aponysus][2])
**Dash focus:** aborted event count + no stuck delivering leases

## Demo 6: Structured outcomes + timeline

**Command:** `make demo timeline`
**Flow:** force a few retries; then query `GET /events/{id}/timeline`
**Shows:** `execute(..., capture_timeline=True)` producing a `RetryOutcome.timeline` ([Aponysus][2])
**Dash focus:** not Grafana-heavy; this is an API/UX demo.

## Demo 7: Missing per-class strategy → NO_STRATEGY stop (no RuntimeError)

**Command:** `make demo no-strategy`
**Flow:** intentionally configure a policy that has per-class strategies but omits one retryable class, then trigger that class
**Shows:** stop reason `NO_STRATEGY` (and event `no_strategy_configured`) instead of raising ([Aponysus][1])
**Dash focus:** stop reasons panel

## Demo 8: Per-class max attempts = 0 (disable retries for a class)

**Command:** `make demo per-class-zero`
**Flow:** set `per_class_max_attempts[PERMISSION]=0` (or similar) and trigger that class
**Shows:** “0 means no retries” semantics ([Aponysus][2])
**Dash focus:** stop reasons + attempt counts

## Demo 9: Hook failure isolation (observability failures don’t break retries)

**Command:** `make demo hook-failure`
**Flow:** configure a deliberately flaky metric hook (throws 30% of the time)
**Shows:** retries continue unaffected; hook failures are swallowed unless you wrap/log them ([Aponysus][6])
**Dash focus:** still see normal redress behavior; optionally show a separate “hook_failed_total” metric.

---

# Dashboard layout (Grafana)

I’d ship **one main dashboard** with collapsible rows, plus 1–2 detail dashboards.

## Dashboard: “Redress Lab Overview”

### Row 1: Global

1. **Event rate by service + event**

* `sum by (service, event) (rate(redress_events_total[1m]))`

2. **Top operations by retry rate**

* `topk(10, sum by (operation) (rate(redress_events_total{event="retry"}[5m])))`

3. **Terminal stop reasons**

* `sum by (service, stop_reason) (increase(redress_events_total{stop_reason!=""}[10m]))`

(Stop reasons are a stable small enum set, so this stays clean.) ([Aponysus][5])

### Row 2: Sleep / backoff behavior

4. **Retry sleep p50/p95 by class**

* `histogram_quantile(0.50, sum by (le, class) (rate(redress_sleep_seconds_bucket[5m])))`
* `histogram_quantile(0.95, sum by (le, class) (rate(redress_sleep_seconds_bucket[5m])))`

5. **Retry-After honored**

* A panel scoped to `class="RATE_LIMIT"` and `operation="proxy.rate_limit"` showing sleep distribution.

### Row 3: Circuit breaker

6. **Breaker events**

* `sum by (service, event) (rate(redress_events_total{event=~"circuit_.*"}[1m]))` ([Aponysus][5])

7. **Breaker rejects**

* `sum by (service, operation) (rate(redress_events_total{event="circuit_rejected"}[5m]))` ([Aponysus][5])

8. **Breaker state gauge (optional but nice)**

* You implement a gauge like `rrlab_circuit_state{service,target}` = 0/1/2.
* Display as stat or state timeline.

### Row 4: Worker / queue

9. **Queue depth by status**

* `rrlab_queue_depth{status="PENDING"}` etc

10. **Due vs scheduled**

* due = `PENDING` where `next_attempt_at <= now()` (you can compute this in-process and export as a gauge)
* scheduled = `status="SCHEDULED"`

11. **Lease health**

* “leases expiring soon” gauge
* “stuck delivering” gauge

### Row 5: Delivery outcomes

12. **Delivered vs failed**

* `increase(rrlab_events_terminal_total{outcome="DELIVERED"}[10m])`
* `increase(rrlab_events_terminal_total{outcome="FAILED"}[10m])`

13. **End-to-end latency p50/p95**

* `histogram_quantile(0.95, sum by (le) (rate(rrlab_delivery_latency_seconds_bucket[5m])))`

## Dashboard: “Redress Traces”

A very small helper dashboard:

* Link to Tempo search by `service.name`
* Top N traces panel
* “Open trace for last demo run” notes printed by scenario-runner

Why: otel_hooks can emit spans/metrics for retries and breaker behavior. ([Aponysus][5])

---

# Implementation plan (milestones)

This is sequenced so you get an impressive “working demo” early, then harden.

## Milestone 0: Repo scaffold + tooling

**Deliverables**

* `uv` project, `pyproject.toml`, lint/test config
* Dockerfile + docker-compose skeleton
* Makefile with `make up/down/logs`

**Done when**

* `make up` starts “hello world” service + Grafana/Prometheus

## Milestone 1: Observability baseline

**Deliverables**

* Prometheus scrape config
* Grafana provisioning + empty dashboard shell
* OTEL collector + Tempo + FastAPI tracing wiring

**Done when**

* You can see a trace from a FastAPI endpoint in Grafana Tempo
* You can see a Prometheus metric scraped from one service

## Milestone 2: downstream-sim (deterministic chaos)

**Deliverables**

* behavior profiles + control endpoint
* metrics: request counts by route/status + latency histogram

**Done when**

* scenario-runner can flip downstream behavior deterministically

## Milestone 3: proxy-api (request-path redress)

**Deliverables**

* proxy endpoints using redress `Policy/Retry` and `CircuitBreaker` ([Aponysus][2])
* result-based retries and Retry-After demo behavior ([Aponysus][2])
* metrics hook wired to Prometheus using redress contract labels ([Aponysus][5])

**Done when**

* Demo 1 (Retry-After) works and shows retries/sleep in Grafana

## Milestone 4: Postgres schema + dispatcher-api ingest

**Deliverables**

* migrations
* `POST /events` ingests into `events` table
* basic `GET /events/{id}`

**Done when**

* can ingest events and see them pending in DB

## Milestone 5: worker v1 (durable delivery + DEFER scheduling)

**Deliverables**

* claim/lease loop
* delivery attempt via redress `execute()` ([Aponysus][4])
* **sleep handler persists next_attempt_at and returns DEFER** ([Aponysus][2])
* abort_if on shutdown ([Aponysus][2])

**Done when**

* Demo 2 (DEFER scheduling) works

## Milestone 6: attempt lifecycle persistence + admin timeline

**Deliverables**

* use `on_attempt_start`/`on_attempt_end` to persist attempts ([Aponysus][1])
* `GET /events/{id}/attempts`
* `GET /events/{id}/timeline` using `RetryOutcome.timeline` optionally ([Aponysus][4])

**Done when**

* Demo 6 (timeline) works

## Milestone 7: circuit breaker demo end-to-end

**Deliverables**

* per-destination breaker
* breaker events visible in metrics ([Aponysus][5])
* dashboards show breaker lifecycle

**Done when**

* Demo 4 (breaker lifecycle) works and is obvious in Grafana

## Milestone 8: scenario-runner CLI (the UX multiplier)

**Deliverables**

* `lab demo ...` commands for all demos
* prints: which Grafana dashboard row to open, which trace attribute to search

**Done when**

* someone can clone → `make up` → run 3 demos without reading your code

## Milestone 9: dashboards polished

**Deliverables**

* “Overview” dashboard with the rows described above
* “Worker” dashboard (queue + outcomes)
* “Proxy” dashboard (request-path)

**Done when**

* Each demo has 2–3 panels that clearly “tell the story”

## Milestone 10: Docs (architecture + walkthrough)

**Deliverables**

* `docs/architecture.md` (diagrams + key decisions)
* `docs/demos.md` (demo commands + expected events/stop reasons)
* `docs/dashboards.md` (panel map + what each means)

**Done when**

* repo reads like a product, not a scratchpad

## Milestone 11: AWS deployment (creator-mandatory, user-optional)

You wanted AWS not optional for you. So this repo should include it as a “supported path”, but still let casual users run local only.

**Plan**

* Terraform in `infra/aws/`
* ECS Fargate (services: dispatcher-api, proxy-api, downstream-sim optional, worker)
* RDS Postgres
* ALB for the APIs
* ADOT/OTEL collector sidecar exporting traces (Tempo in-cluster or AWS tracing backend)
* Prometheus/Grafana: either self-hosted on ECS/EC2 or use managed equivalents

**Done when**

* `terraform apply` brings up the stack, and a single demo run produces metrics/traces.

(And yes, this is a lot — but it’s the “serious” part of the showcase.)

---

# Key design decisions (to keep the lab from derailing)

1. **Deterministic chaos > random chaos**
   Random failures are fun but they don’t teach.

2. **Durable scheduling happens in the sleep handler**
   That’s the differentiator. Redress explicitly supports this pattern. ([Aponysus][2])

3. **Attempt logs are persisted via lifecycle hooks**
   It’s both a demo and a real operational feature. ([Aponysus][1])

4. **Stable labels only**
   Follow the redress tags contract (`operation`, `class`, `err`, `stop_reason`, `cause`, `state`). Avoid per-event IDs in Prometheus labels. ([Aponysus][5])

---

If you want, I can also write the initial `README.md` structure for this repo (quickstart + demo table + dashboard links), because that’s where these labs usually win or lose.

[1]: https://aponysus.github.io/redress/changelog/ "Changelog - redress"
[2]: https://aponysus.github.io/redress/usage/ "Usage - redress"
[3]: https://aponysus.github.io/redress/reference-flows/ "Reference flows - redress"
[4]: https://aponysus.github.io/redress/api/ "API reference - redress"
[5]: https://aponysus.github.io/redress/observability/ "Observability - redress"
[6]: https://aponysus.github.io/redress/safety-resilience/ "Safety and resilience - redress"
