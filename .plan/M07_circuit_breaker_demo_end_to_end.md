# Milestone 07 — Circuit breaker demo end-to-end

## Goal
Make circuit breaker behavior **obvious** and measurable:
- breaker opens after repeated failures
- requests are rejected quickly while open
- breaker transitions to half-open and then closes on recovery
- breaker events are exported via redress metrics hook

This should work in BOTH:
- proxy-api request path
- worker durable delivery path (more important)

## Non-goals
- Advanced breaker dashboards (that’s M09)
- Distributed breaker state across replicas (keep it in-process)

## Required behavior
- Each service has its own breaker instance (proxy-api breaker separate from worker breaker).
- Breaker is shared across operations within the service.
- Breaker thresholds configurable via env:
  - `RRLAB_BREAKER_FAILURE_THRESHOLD` (default 5)
  - `RRLAB_BREAKER_WINDOW_S` (default 30)
  - `RRLAB_BREAKER_RECOVERY_TIMEOUT_S` (default 15)

## Implementation steps

### Step 1 — Ensure redress breaker is actually attached
In proxy-api and worker:
- policy builder must do `Policy(retry=retry, circuit_breaker=breaker)`
- do not instantiate a breaker per call; instantiate once per process

### Step 2 — Ensure failures count toward breaker
For HTTP result retries:
- make sure your result classifier marks 5xx as retryable (SERVER_ERROR)
- ensure your strategies include SERVER_ERROR so retries happen, and breaker sees failures

### Step 3 — Metrics for breaker events
In your redress metric hook, track these events (strings):
- `circuit_opened`
- `circuit_rejected`
- `circuit_half_open`
- `circuit_closed`

Export them via:
- `rrlab_redress_events_total{event="circuit_opened", ...}` etc

Redress documents the metric hook event flow and expects stable event names. citeturn4view0

### Step 4 — Worker behavior when breaker rejects
When breaker rejects an attempt:
- redress will raise `CircuitOpenError` (as seen in prior integration patterns)
- worker must catch this and schedule the event:
  - next_attempt_at = now + recovery_timeout_s
  - status = SCHEDULED
- record in attempts timeline:
  - either special row or last attempt with summary “circuit_open”

### Step 5 — Add demo endpoint(s)
Add to dispatcher-api:
- `POST /admin/demo/breaker`
  - sets downstream profile to hard-fail (e.g. fail_first_n_then_ok with N large)
  - ingests a batch of events (e.g. 20)
  - returns ids

Also add to proxy-api:
- `POST /proxy/demo/breaker`
  - sets downstream to hard-fail
  - runs a burst of proxy calls (e.g. 50) to trip breaker
  - returns summary counts (success/fail/rejected)

### Step 6 — Tests (minimal)
- unit test classification marks 500 as retryable
- unit test breaker instance is singleton (same object reused)

## Acceptance criteria
1. Under hard-fail downstream profile, breaker opens (metrics show `circuit_opened`).
2. While open, calls are rejected quickly (metrics show `circuit_rejected`).
3. After recovery timeout and downstream restored, breaker closes (`circuit_closed`).
4. Worker schedules breaker-rejected events and does not hot-loop.

## Pitfalls
- If you create breaker per call, it will never open.
- If your classifier marks 500 as PERMANENT, breaker won’t see failures as retryable.
- Do not label breaker events with event_id.

## Suggested commit message
`M07: wire circuit breaker lifecycle + demo drivers + metrics`
