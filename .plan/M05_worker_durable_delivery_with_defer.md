# Milestone 05 — Worker v1 (durable delivery + DEFER scheduling)

## Goal
Implement the worker loop that:
- claims due events from Postgres using leasing
- attempts delivery to destination URL
- wraps attempts in **redress Policy.execute**
- uses a **sleep handler that persists scheduling DURABLY** and returns `SleepDecision.DEFER`

This milestone is the core v1.1.0 showcase: “defer instead of sleeping” to make retries durable.

## Non-goals
- Attempt table persistence (M06)
- Fancy scenario CLI (M08)
- Polished dashboards (M09)

## Required worker behaviors
### Claiming/leasing
- worker periodically claims events that are due and unleased (or lease expired)
- claimed events move to status `DELIVERING`, with:
  - `lease_owner = <worker_id>`
  - `lease_expires_at = now + lease_seconds`

### Eligibility (“due”)
Event is due if:
- `status in ('PENDING','SCHEDULED')`
- AND (`next_attempt_at IS NULL OR next_attempt_at <= now`)
- AND (`available_at <= now`)

### Delivery attempt
- Use httpx to POST to `destination.url`
- Include headers:
  - `X-Redress-Event-ID`
  - `X-Redress-Attempt`
  - plus any stored correlation headers (optional)

### Retry envelope (redress)
- Build Policy like the working pattern you used previously:
  - `Retry(classifier=..., result_classifier=..., strategy=..., strategies={...}, deadline_s=..., max_attempts=..., max_unknown_attempts=...)`
  - `Policy(retry=retry, circuit_breaker=breaker)`
- Call `policy.execute(attempt_fn, ..., sleep=defer_sleep, abort_if=..., on_attempt_start=..., on_attempt_end=...)`

### Durable scheduling via sleep handler (CRITICAL)
Your sleep handler must:
1. Compute `next_attempt_at = now + sleep_s`
2. Persist `events.next_attempt_at = next_attempt_at`
3. Persist `events.status = 'SCHEDULED'`
4. Persist `events.attempt_count` and `events.last_attempt_at` if a new attempt occurred
5. Release the lease (optional but recommended)
6. Return `SleepDecision.DEFER`

**This persistence must happen inside the sleep handler**, not after `execute()` returns.
Reason: crash-proof scheduling.

## Implementation steps

### Step 1 — Worker modules
Create:
```
src/rrlab/worker/
  main.py
  policy.py
  classify.py
  deliver.py
  leasing.py
  repo.py   (or reuse dispatcher repo with worker-safe functions)
```

### Step 2 — Worker ID + shutdown
`main.py`:
- create `_STOP = threading.Event()`
- install SIGINT/SIGTERM handlers to set `_STOP`
- worker_id = `hostname-pid`

### Step 3 — Claim query (SQL)
Implement `claim_due_events(session, now, batch_size, worker_id, lease_seconds) -> list[Event]`:
- must be atomic-ish to avoid double-claim:
  - SELECT ... FOR UPDATE SKIP LOCKED (Postgres) is preferred.
- Update claimed rows to `DELIVERING` + lease fields.

### Step 4 — Delivery function
`deliver.py`:
- `deliver_event(event, attempt_number, timeout_s) -> httpx.Response`
- do not raise for non-2xx

### Step 5 — Classification + policy builder
`classify.py`:
- same HTTP classifier logic as proxy (reuse by importing proxy classifier if you want)

`policy.py`:
- `build_policy(settings, breaker) -> Policy`

Use a single breaker instance per worker process (shared across events) to show breaker behavior.

### Step 6 — DEFER sleep handler (persist scheduling)
In `_process_event(event)` define:

- `attempt_number = event.attempt_count`
- `attempt_in_flight = False` toggled by on_attempt_start/end
- abort_if returns true only when stop event is set and not attempt_in_flight
- attempt fn increments attempt_number and does delivery

Sleep handler closure must have access to:
- `event.id`
- `attempt_number` (current)
- DB session (IMPORTANT)
- `now` (fresh at handler call)

Pseudo-logic:

```
def sleep(ctx, sleep_s):
    now = utcnow()
    next_attempt_at = now + timedelta(seconds=sleep_s)
    mark_scheduled(
        id=event.id,
        attempt_count=attempt_number,
        last_attempt_at=now,
        next_attempt_at=next_attempt_at,
        last_error_class=ctx.last_class? (if accessible) else None,
        last_error_summary="scheduled"
    )
    release_lease(event.id)   # optional
    session.flush()
    return SleepDecision.DEFER
```

If redress doesn’t expose class in ctx, store only scheduling timing here. You can store error class after `execute()` returns if needed (but scheduling must be durable here).

### Step 7 — Handling execute outcome
After `policy.execute(...)` returns:
- if `outcome.ok`:
  - set `status='DELIVERED'`, clear next_attempt_at, clear lease
- else if stop_reason == SCHEDULED:
  - do NOT re-write next_attempt_at (sleep handler already did)
  - ensure lease is cleared
- else if stop_reason == ABORTED:
  - release lease and leave status as-is (or revert to PENDING)
- else:
  - set status FAILED, persist:
    - terminal_stop_reason
    - last_error_class
    - last_error_summary
  - clear lease

### Step 8 — Queue metrics (simple)
Expose gauges from worker:
- `rrlab_queue_depth{status}`
- `rrlab_queue_due_total`
- `rrlab_queue_scheduled_total`

Compute with SQL count queries once per loop.

### Step 9 — Tests (minimum)
- Unit test for “sleep handler persists scheduling”
  - mock session + repo calls; verify `mark_scheduled` called with correct next_attempt_at and returns DEFER.
- Unit test for claim query is hard without Postgres; add TODO for integration.

## Acceptance criteria
1. Ingest an event via dispatcher and it becomes DELIVERED when downstream is ok.
2. Set downstream profile to rate_limit; ingest event; worker schedules it (status SCHEDULED + next_attempt_at populated) and does not hot-loop.
3. If you kill the worker immediately after scheduling, the event does not get retried until after next_attempt_at when worker restarts.

## Pitfalls
- If you update `next_attempt_at` only after execute returns, you lose crash-proof durability.
- Don’t keep the lease while scheduled; release it so another worker can pick it up later.
- Ensure “due” query respects next_attempt_at.

## Suggested commit message
`M05: implement worker durable delivery using redress execute + DEFER scheduling`
