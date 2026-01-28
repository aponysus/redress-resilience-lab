# Architecture

## Diagram

```
                +-----------------------+
                | Grafana / Prometheus  |
                | Tempo / OTEL Collector|
                +-----------+-----------+
                            ^
                            |
                    /metrics, traces
                            |
+-------------------+       |       +--------------------+
| proxy-api         +--------------->| downstream-sim     |
| /proxy/call       |               | /work + /admin/*   |
| redress + breaker |               | deterministic chaos|
+--------+----------+               +--------------------+
         |
         | enqueue
         v
+-------------------+       +-------------------+
| dispatcher-api    +<----->| Postgres          |
| /events           |       | events + attempts |
| /timeline         |       +-------------------+
+--------+----------+
         ^
         | claim + deliver
         |
+--------+----------+
| worker            |
| redress execute   |
| DEFER scheduling  |
+-------------------+
```

## Request path demo (proxy-api)

- proxy-api calls downstream-sim /work using redress Retry + CircuitBreaker.
- Result classifier marks 5xx as retryable, 429 as rate-limit with Retry-After.
- The proxy demo endpoints drive retries and breaker transitions on demand.

## Durable delivery demo (dispatcher + worker)

- dispatcher-api stores events in Postgres and exposes /events and /timeline.
- worker claims due events, delivers to downstream-sim, and persists attempts.
- The worker uses Policy.execute() with abort_if for graceful shutdown.

## Downstream-sim deterministic chaos

- downstream-sim supports admin profiles that produce fixed behavior patterns.
- Profiles are resettable, allowing deterministic demos and repeatable results.

## Why DEFER scheduling is crash-proof

- The worker sleep handler persists next_attempt_at inside the sleep handler.
- It returns SleepDecision.DEFER so the policy exits without sleeping in-process.
- If the worker crashes, the schedule is already durable in Postgres.

## Data model overview

- events: one row per event with status, attempt_count, next_attempt_at, leases.
- attempts: one row per delivery attempt with timing, error_class, stop_reason,
  and optional sleep_s to explain scheduling.

## Circuit breaker placement

- proxy-api has its own breaker instance for request-path behavior.
- worker has its own breaker instance for durable delivery behavior.
- Each service uses a singleton breaker per process (no cross-service sharing).
