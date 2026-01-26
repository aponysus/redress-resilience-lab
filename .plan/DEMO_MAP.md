# Redress Resilience Lab — Demo Map

This is the “demo contract”: each demo must be deterministic, and it must prove a specific redress capability with visible evidence in:
- metrics (Grafana/Prometheus)
- traces (Tempo)
- API state (`/events/{id}`, `/timeline`)

If a demo can’t be verified with those three, it’s not a good demo.

---

## Quick index

### Golden demos (must be rock-solid)
1) `retry-after`  
2) `defer-crashproof`  
3) `breaker`

### Core demos
4) `defer`  
5) `abort`  
6) `timeline`

### Advanced demos (optional but very compelling)
7) `no-strategy`  
8) `per-class-zero`  
9) `hook-failure`  
10) `load`

---

## Demo summary table

| Demo | Proves | Path | Downstream profile | Primary evidence |
|---|---|---|---|---|
| retry-after | result retries + Retry-After honored | proxy-api | rate_limit | sleep distribution matches Retry-After; retry→success |
| defer | DEFER scheduling into DB | worker | fail_first_n_then_ok (N=2) | event becomes SCHEDULED with next_attempt_at, later DELIVERED |
| defer-crashproof | scheduling survives worker crash | worker | fail_first_n_then_ok (N large) | no retry before next_attempt_at after worker restart |
| breaker | breaker lifecycle + rejects | proxy+worker | hard fail then ok | circuit_opened/rejected/closed visible; reject counts spike |
| abort | cooperative abort drains safely | worker | hard fail | stop_reason=ABORTED; no stuck leases |
| timeline | attempt history explains outcome | worker | flaky_500 or fail_first_n | `/timeline` shows attempts, classes, sleep_s |
| no-strategy | NO_STRATEGY stop without exception | worker | trigger omitted class | stop_reason=NO_STRATEGY; terminal fail is clean |
| per-class-zero | per-class max attempts = 0 disables retries | worker | trigger class | terminal fail after 1 attempt with max-per-class |
| hook-failure | hook failures don’t break retry loop | proxy+worker | any | retries succeed while hook errors logged |
| load | stability under sustained traffic | both | mixed | dashboards stable; no cardinality blowups |

---

## Dashboard map (where to look)

Assumes these dashboards exist (Milestone 09):
- **RRLab Overview**
- **RRLab Worker / Queue**
- **RRLab Proxy API**

Key panels to reference in demo output:
- Overview:
  - “Redress events by service/event”
  - “Retries by class”
  - “Sleep p50/p95 by class”
  - “Terminal stop reasons”
  - “Breaker events”
- Worker / Queue:
  - “Queue depth by status”
  - “Due vs scheduled”
  - “Delivered vs failed”
  - “Lease health”
- Proxy:
  - “Proxy request rate”
  - “Proxy retries”
  - “Proxy latency”

---

# Detailed demo specs

Each demo spec below is written so an LLM agent can implement it without guessing.

---

## Demo: retry-after (GOLDEN)

### What it proves
- `result_classifier` controls retry decisions without raising exceptions.
- `Classification.retry_after_s` is honored via `retry_after_or(...)`.
- Retries and sleeps are visible in metrics and traces.

### Setup
- Set downstream-sim profile: `rate_limit`
  - First 2 requests to `/work`: 429 + `Retry-After`
  - 3rd request: 200

### Execution
- Call proxy-api `/proxy/call` (or `/proxy/demo/retry-after`)
- proxy-api uses redress `Policy.call()` around an httpx request (no raise_for_status).

### Expected redress events
- `retry` at least once
- `success` once

### Expected metrics
- `rrlab_redress_events_total{service="proxy-api", event="retry"} > 0`
- sleep histogram for `class="RATE_LIMIT"` shows a mode near the configured Retry-After seconds

### Expected traces
- proxy server span
- client span to downstream
- downstream server span

### Verification
- Response is 200
- Response includes note that initial 429 occurred (can include attempt count if you choose)
- Grafana: retries by class shows RATE_LIMIT

---

## Demo: defer (CORE)

### What it proves
- Worker uses `Policy.execute()` and **defers** sleeps to durable scheduling.
- Event status transitions PENDING → DELIVERING → SCHEDULED → DELIVERED.

### Setup
- Downstream profile: `fail_first_n_then_ok` with N=2

### Execution
- Ingest one event via dispatcher `POST /events`
- Worker attempts delivery; first attempt fails; redress schedules; sleep handler writes `next_attempt_at` and returns DEFER.
- Worker later re-claims and succeeds.

### Expected redress events (worker)
- `retry` or `scheduled` depending on how you model deferred behavior in hooks
- `success`

### Expected DB state transitions
- After first failure: event status is `SCHEDULED`, `next_attempt_at` set in the future
- Eventually: event status is `DELIVERED`, `next_attempt_at` cleared

### Expected dashboards
- Worker / Queue: “Due vs scheduled” shows scheduled > 0 then returns to 0
- Overview: retries by class show SERVER_ERROR/TRANSIENT depending on your classifier

### Verification
- Poll `GET /events/{id}` until `DELIVERED`

---

## Demo: defer-crashproof (GOLDEN)

### What it proves
- Scheduling is crash-proof because persistence happens **inside** the redress sleep handler.
- Worker crash does not cause immediate hot-loop retries.

### Setup
- Downstream: `fail_first_n_then_ok` with N=100 (effectively “fail for a while”)
- Configure worker retry strategy so it schedules a retry with a non-trivial sleep (e.g. 20–30s)
  - easiest: use a capped jitter with max around 30s, base around 10s, or use a strategy that yields 30s on first retry for demo mode.

### Execution
1) Ingest one event.
2) Wait until event becomes `SCHEDULED` and capture `next_attempt_at`.
3) Kill worker container (`docker compose kill worker`).
4) Restart worker (`docker compose up -d worker`).
5) Confirm: no attempt is recorded before `next_attempt_at`.

### Expected metrics
- No spike in retries immediately after restart.
- Queue shows scheduled remains scheduled until due time.

### Verification
- `/events/{id}` shows same `next_attempt_at` before and after crash.
- `/events/{id}/timeline` shows no additional attempt prior to that timestamp.

Implementation note:
- This demo should fail (visibly) if someone moves scheduling persistence out of the sleep handler. That’s intentional.

---

## Demo: breaker (GOLDEN)

### What it proves
- Breaker lifecycle is visible and prevents waste during meltdown.
- Open breaker causes fast rejects, not repeated slow attempts.
- Breaker recovers when downstream is healthy.

### Setup
- Downstream: hard fail (e.g. always 503, or fail_first_n with large N)

### Execution (worker path recommended)
1) Ingest a burst of events (e.g. 20).
2) Worker begins attempts; after threshold, breaker opens.
3) While open: further attempts are rejected quickly (CircuitOpen-like path).
4) Flip downstream to OK.
5) After recovery timeout: breaker half-opens and closes.

### Expected metrics
- `rrlab_redress_events_total{event="circuit_opened"} > 0`
- `rrlab_redress_events_total{event="circuit_rejected"} increases while open`
- `rrlab_redress_events_total{event="circuit_closed"} > 0` after recovery

### Verification
- Timeline shows “circuit open” summaries during open period.
- Dashboards show rejects increase and attempt latency decreases while open.

---

## Demo: abort (CORE)

### What it proves
- Worker uses cooperative abort (`abort_if`) to stop cleanly.
- No stuck leases; no “DELIVERING forever”.

### Setup
- Downstream: hard fail (so worker will retry)
- Ingest several events

### Execution
- While worker is retrying, send SIGTERM to worker container (`docker compose stop worker`).
- Restart worker.

### Expected results
- Events are not stuck in DELIVERING after restart.
- Stop reason (if you model abort as terminal) is ABORTED, OR events are safely requeued (if you model abort as non-terminal). Pick one policy and be consistent.

### Verification
- Count of leases stuck is 0.
- Events continue to process after restart.

---

## Demo: timeline (CORE)

### What it proves
- An operator can understand what happened from the timeline alone.
- Attempt rows are complete and consistent with classifier.

### Setup
- Downstream: flaky_500 or fail_first_n_then_ok

### Execution
- Ingest event and wait until delivered (or failed).
- Call `/events/{id}/timeline`.

### Expected timeline fields
- attempt number
- started_at/ended_at
- duration
- http_status or exception_type
- error_class
- sleep_s (when scheduled)
- summary

### Verification
- timeline shows 2+ attempts for a retrying scenario

---

## Demo: no-strategy (ADVANCED)

### What it proves
- Missing per-class strategy yields `StopReason.NO_STRATEGY` cleanly instead of a random runtime failure.
- This is a sharp edge many retry libs handle poorly.

### Setup
- Create a special policy configuration for this demo that:
  - marks some class as retryable
  - omits a strategy for it

### Execution
- Trigger that class via downstream behavior.
- Ensure worker ends with terminal stop reason.

### Verification
- event is FAILED with terminal_stop_reason = NO_STRATEGY
- dashboard stop reasons panel reflects it

---

## Demo: per-class-zero (ADVANCED)

### What it proves
- `per_class_max_attempts[CLASS]=0` disables retries for that class.

### Setup
- Configure policy for one class (e.g. PERMISSION/AUTH) with per-class max attempts = 0.
- Downstream returns 401 or 403.

### Expected behavior
- single attempt
- terminal stop reason indicates per-class max attempts exceeded (or equivalent)

---

## Demo: hook-failure (ADVANCED)

### What it proves
- hook failures do not break retry logic; they’re isolated.
- helpful for real-world telemetry stacks that sometimes fail.

### Setup
- Provide an env var to enable a “flaky hook mode” that raises in 30% of hook calls.

### Execution
- run any demo; ensure actual retry results are unaffected

### Verification
- retries still behave normally
- hook errors are logged separately

---

## Demo: load (ADVANCED)

### What it proves
- Metrics stay sane (no cardinality explosion)
- worker stays stable under sustained ingestion

### Execution
- run load generator for N seconds/RPS
- monitor dashboards

### Verification
- Prometheus remains responsive
- Grafana panels render without “too many time series”

---

## Demo output template (what CLI should print)

Every demo should print something like:

- `Demo: defer-crashproof`
- `Event ID: <uuid>`
- `Inspect: http://localhost:8080/events/<id>`
- `Timeline: http://localhost:8080/events/<id>/timeline`
- `Grafana: http://localhost:3000 (Dashboard: RRLab Worker / Queue → panels: Due vs scheduled, Queue depth)`
- `Expected: no attempts before next_attempt_at=<timestamp>`

This makes the demo self-guided and removes the “read docs first” barrier.
