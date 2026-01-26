# Milestone 03 — proxy-api (request-path retries with redress)

## Goal
Implement `proxy-api`: a FastAPI service demonstrating **request-path** resilience using redress:
- result-based retries for HTTP responses (do NOT `raise_for_status`)
- Retry-After support via `Classification(... retry_after_s=...)`
- per-class strategies with `retry_after_or(...)`
- circuit breaker protection

The “win” here is that an operator can see retries/backoff/breaker behavior in metrics/traces without custom retry logic.

## Non-goals
- Durable scheduling (that’s the worker)
- Complex routing/auth

## Required endpoints
1. `GET /health`
2. `GET /metrics` (already from M01)
3. `POST /proxy/call`
   - body: `{ "mode": "<string>", "payload": {...} }`
   - mode selects which downstream endpoint you call (in M02 we standardized on `/work`; use that)
   - returns:
     - downstream status, body (truncated), headers subset (include Retry-After if present)

4. `POST /proxy/demo/retry-after`
   - This endpoint should:
     1) set downstream profile to `rate_limit` (via its admin endpoint)
     2) perform a single “client request” through redress to downstream `/work`
     3) return the final response plus a note about what to look at in Grafana

(Yes, proxy-api is allowed to “drive” downstream-sim for demos; it’s a lab.)

## Redress integration requirements (prescriptive)
Use these exact building blocks (mirrors proven integration patterns):

- Classifier functions:
  - `classify_exception(exc: BaseException) -> ErrorClass | Classification`
  - `classify_result(resp: httpx.Response) -> ErrorClass | Classification | None`
- Policy builder:
  - `Retry(... result_classifier=classify_result, classifier=classify_exception, ...)`
  - base strategy: `decorrelated_jitter(base_s=0.2, max_s=3.0)`
  - rate limit strategy: `retry_after_or(decorrelated_jitter(base_s=0.5, max_s=10.0))`
  - `strategies={ ErrorClass.RATE_LIMIT: rate_limit_strategy, ErrorClass.SERVER_ERROR: base_strategy, ErrorClass.TRANSIENT: base_strategy, ErrorClass.UNKNOWN: base_strategy }`
- CircuitBreaker:
  - configure via env (defaults OK)
- Use `Policy(retry=retry, circuit_breaker=breaker)` (new API shape)
- Make request calls using `policy.call(do_httpx_request, on_metric=..., on_log=..., operation="proxy.call")`

The redress README specifies the metric hook signature: `metric_hook(event, attempt, sleep_s, tags)` and shows using `policy.call(..., on_metric=metric_hook)`. citeturn4view0

## Implementation steps

### Step 1 — Create modules
Create:
```
src/rrlab/proxy_api/
  classify.py
  policy.py
  client.py
  routes.py
  main.py
```

### Step 2 — HTTP classifier for downstream-sim
`classify.py`:
- Parse `Retry-After`:
  - if digits: seconds
  - else parse RFC 1123 date to seconds delta
  - clamp to max 3600
- `classify_result(resp)`:
  - 2xx → None
  - 429 → `Classification(ErrorClass.RATE_LIMIT, retry_after_s=float(seconds))` if header parse succeeded else `ErrorClass.RATE_LIMIT`
  - 5xx → `ErrorClass.SERVER_ERROR`
  - 408/timeouts result → `ErrorClass.TRANSIENT`
  - 4xx (except 429) → `ErrorClass.PERMANENT`
  - else UNKNOWN

`classify_exception(exc)`:
- httpx.RequestError → TRANSIENT
- else UNKNOWN

### Step 3 — Policy builder
`policy.py`:
- `build_policy(settings) -> Policy`
- store breaker as singleton at module level for shared state
- use env-configured thresholds

### Step 4 — HTTP client code
`client.py`:
- Use one shared `httpx.Client` instance (module singleton) to reuse connections.
- `post_work(payload) -> httpx.Response`:
  - calls downstream `/work`
  - returns response (no raise_for_status)

### Step 5 — Routes
`routes.py`:
- `/proxy/call`:
  - calls downstream `/work` using redress `policy.call(...)`
  - returns JSON containing:
    - `status_code`
    - `retry_after` header if present
    - response json/body truncated
- `/proxy/demo/retry-after`:
  - set downstream profile via `httpx` call to downstream admin endpoint:
    - `POST downstream /admin/profile` with body for rate_limit
  - then call `/proxy/call` internally or just reuse same logic

### Step 6 — Observability hooks
Create a minimal redress metric hook in `rrlab/common/metrics.py`:
- counter: `rrlab_redress_events_total{service, operation, event, class, stop_reason, cause, state}`
- histogram: `rrlab_redress_sleep_seconds_bucket{service, operation, class}` (only for retry/scheduled)
Implement function:
- `make_redress_metric_hook(service: str) -> callable(event, attempt, sleep_s, tags)`
  - must not add high-card tags
  - tags come from redress; normalize to low-case strings

Also implement `make_redress_log_hook(service)`:
- logs event + tags in structured form

Wire these in `proxy-api` policy calls.

### Step 7 — Tests
`tests/test_proxy_classifier.py`:
- validate Retry-After parsing (seconds + http-date)

`tests/test_proxy_policy_smoke.py`:
- monkeypatch httpx to return a fake 429 then 200 and ensure `policy.call` returns 200.

## Acceptance criteria
1. `POST /proxy/demo/retry-after` causes downstream to return 429 at least once, then succeed.
2. Prometheus shows increments in `rrlab_redress_events_total` for `event="retry"` and then `event="success"`.
3. No `raise_for_status` is used; retries happen via result classifier.
4. Circuit breaker is configured and can be tripped later (not fully demoed yet).

## Pitfalls
- Don’t include request URLs in metric labels.
- Don’t use per-request unique IDs in tags.
- Keep `operation` values stable and small.

## Suggested commit message
`M03: add proxy-api using redress for request-path retries + Retry-After + breaker`
