# Milestone 06 — Attempt persistence + admin timeline endpoints

## Goal
Add an `attempts` table and persist per-attempt details so you can:
- show an event’s “timeline” (attempt history)
- correlate attempt behavior with redress events and stop reasons
- support a demo that explains what happened without reading logs

## Non-goals
- Fancy UI
- Full-blown analytics

## Database changes (alembic migration)
Add table `attempts`:

- `id` UUID PK
- `event_id` UUID FK to events
- `attempt` int (1-based, monotonic)
- `started_at` timestamptz
- `ended_at` timestamptz nullable (null if process crashed mid-attempt)
- `duration_ms` int nullable
- `redress_event` text nullable (optional)
- `error_class` text nullable
- `stop_reason` text nullable
- `cause` text nullable (`"exception"` or `"result"`)
- `sleep_s` float nullable
- `http_status` int nullable
- `exception_type` text nullable
- `summary` text nullable (short)
Indexes:
- `(event_id, attempt)`

## API changes (dispatcher-api)
Add endpoints:

1. `GET /events/{id}/attempts`
   - returns attempt list ordered by attempt asc

2. `GET /events/{id}/timeline`
   - alias for attempts (same response shape)
   - keep because “timeline” is a good demo name

3. `POST /events/{id}/requeue`
   - resets event to `PENDING`, clears:
     - lease fields
     - next_attempt_at
     - terminal fields
     - attempt_count stays (or resets to 0 — pick one and document)
   - For this lab, **reset attempt_count to 0** to keep timelines easy.

## Worker changes (persist attempts)
Persist attempt rows in the worker around each delivery attempt.

### Requirements
- On each attempt start:
  - insert attempt row with started_at
- On attempt end:
  - update the row with ended_at, duration_ms, classification details:
    - http_status if response
    - exception_type if exception
    - error_class computed by using the SAME classify_* functions used by redress
    - cause = "result" or "exception"

### How to avoid duplication with redress
You are allowed to compute classification in the attempt function *because* you’re using the same classifier functions that the policy uses. That keeps the timeline consistent with redress decisions.

### Also persist “sleep scheduled” attempt
When redress schedules a retry, record a synthetic attempt event:
- either:
  - store `sleep_s` on the last attempt row
  - OR
  - insert an “attempt event” row with `redress_event="scheduled"` and `sleep_s`
For simplicity:
- update last attempt row to include `sleep_s` if scheduled after it.

## Implementation steps

### Step 1 — Migration + models
Update `dispatcher_api/models.py` to include `Attempt` model.
Add repo functions:
- `create_attempt_start(session, event_id, attempt, started_at) -> Attempt`
- `finish_attempt(session, attempt_id, ended_at, duration_ms, ...)`
- `list_attempts(session, event_id)`

### Step 2 — Dispatcher routes
Add the endpoints described above.
For `/requeue`:
- also delete attempts for that event (recommended for clean demos)

### Step 3 — Worker instrumentation
In worker `_attempt_delivery`:
- before doing httpx call:
  - create attempt row and hold attempt_id
- in `except` block:
  - finish attempt with exception metadata then re-raise
- on success response:
  - finish attempt with http_status and error_class based on classify_result(resp)

In the redress sleep handler:
- after persisting event scheduling:
  - update the last attempt row to include `sleep_s` and optionally `redress_event="scheduled"`

### Step 4 — Tests
- Test that `requeue` resets status and clears attempts.
- Unit test that attempt persistence is called on both exception and result paths.

## Acceptance criteria
1. Run a delivery that retries 2–3 times; `GET /events/{id}/attempts` shows 2–3 rows.
2. Scheduling includes `sleep_s` on the last attempt row.
3. `POST /events/{id}/requeue` resets event and clears attempts.

## Pitfalls
- Don’t store raw exception messages; store type + short summary to keep logs safe.
- Keep error_class values aligned to redress ErrorClass names.

## Suggested commit message
`M06: add attempts table + worker attempt persistence + timeline endpoints`
