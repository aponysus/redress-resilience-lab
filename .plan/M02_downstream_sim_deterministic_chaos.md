# Milestone 02 — downstream-sim (deterministic chaos downstream)

## Goal
Implement `downstream-sim`: a small HTTP service that can be switched between deterministic failure profiles and emits clear metrics.

This service is the “truth machine” that makes demos repeatable.

## Non-goals
- No redress usage inside downstream-sim
- No database persistence (in-memory state is fine)

## Required endpoints
### Control plane
1. `GET /admin/profile`
   - returns current profile JSON (including counters state if helpful)

2. `POST /admin/profile`
   - request body sets behavior profile
   - returns applied profile JSON

3. `POST /admin/reset`
   - resets counters/state so tests and demos are repeatable

### Data plane
4. `POST /work`
   - accepts JSON payload (ignored or echoed)
   - responds according to active profile

5. `GET /health`
   - always `200`

## Behavior model (prescriptive)
Create a `BehaviorProfile` pydantic model:

- `name: str` enum-like (string) with values:
  - `"ok"`
  - `"rate_limit"`
  - `"flaky_500"`
  - `"timeout"`
  - `"disconnect"`
  - `"permanent_400"`
  - `"auth_401"`
  - `"unknown_520"`
  - `"fail_first_n_then_ok"`

- `fail_first_n: int = 0` (only for fail_first_n_then_ok)
- `retry_after_mode: str = "seconds"` for rate limiting:
  - `"seconds"` → set `Retry-After: <int>`
  - `"http_date"` → set `Retry-After: <RFC 1123 date>`
- `retry_after_seconds: int = 7`
- `timeout_seconds: float = 6.0` (for timeout profile)
- `status_code: int = 500` (optional override for flaky_500)

State:
- Maintain an in-memory counter `requests_seen` (global)
- Maintain a per-profile counter map if needed

Determinism rules:
- `flaky_500`: alternate between 500 and 200 by request number (odd=500, even=200)
- `fail_first_n_then_ok`: first N requests return 500, then 200 thereafter until reset
- `rate_limit`: first 2 requests return 429 with Retry-After, then 200
- `timeout`: sleep `timeout_seconds` then return 504 (or optionally never respond)
- `disconnect`: forcibly close connection mid-request (see Implementation note below)
- `unknown_520`: return status 520

## Implementation steps

### Step 1 — Create behavior module
Create:
```
src/rrlab/downstream_sim/
  behavior.py
  routes.py
  metrics.py
  main.py
```

`behavior.py`:
- pydantic model for profile
- global singleton state with a lock (`asyncio.Lock`)
- functions:
  - `get_profile() -> BehaviorProfile`
  - `set_profile(profile) -> BehaviorProfile`
  - `reset_state()`

### Step 2 — Implement routes
`routes.py`:
- FastAPI router with endpoints listed above

`POST /work`:
- increments counters
- chooses response based on current profile

**Retry-After header generation**
- If seconds mode: `Retry-After: str(retry_after_seconds)`
- If http_date mode:
  - date = `now + retry_after_seconds`
  - format RFC 1123 (use `email.utils.format_datetime` with GMT)

**disconnect profile**
- Use `starlette.responses.Response` with `background` task that raises?
This is tricky; a reliable way:
- implement `disconnect` by raising `RuntimeError` before sending response AND configure Uvicorn not to swallow?
If too hard, approximate:
- return `200` with malformed body? (but better: close)
Preferred approach:
- use `StreamingResponse` generator that yields partial content then raises `ConnectionResetError`.
This usually results in client-side `httpx.ReadError` or similar.

### Step 3 — Add metrics
Use Prometheus:
- counter: `rrlab_downstream_requests_total{profile, route, status_code}`
- histogram: `rrlab_downstream_latency_seconds{profile, route}`

Record metrics in middleware or per endpoint (per endpoint is fine).

### Step 4 — Update compose health/ports
Ensure `downstream-sim` still listens on port 8082.

### Step 5 — Tests
Add `tests/test_downstream_sim_profiles.py`:
- Using TestClient:
  - set profile to rate_limit seconds
  - call `/work` twice -> 429 with Retry-After
  - third call -> 200
  - reset -> counters restart
- test fail_first_n_then_ok determinism

## Acceptance criteria
1. `POST /admin/profile` changes behavior immediately.
2. Deterministic sequences match rules above.
3. `/metrics` contains `rrlab_downstream_requests_total`.
4. Tests pass.

## Pitfalls
- Avoid random failures; keep deterministic.
- Keep headers exactly as specified (`Retry-After` capitalization doesn’t matter, value does).
- Ensure profile changes are concurrency-safe.

## Suggested commit message
`M02: implement downstream-sim with deterministic chaos profiles + metrics`
