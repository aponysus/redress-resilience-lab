# Milestone 04 — Postgres schema + dispatcher-api ingest (durable events)

## Goal
Implement the durable “dispatcher” data model and ingestion API:
- events stored in Postgres
- basic leasing fields exist but leasing logic can be minimal now
- `POST /events` creates a delivery event
- `GET /events/{id}` returns status

This milestone lays the groundwork for the worker to do durable retries later.

## Non-goals
- Worker does not need to process events yet (that’s M05)
- Attempt-level persistence can wait (M06)

## Database schema (prescriptive)
Use Alembic for migrations.

### Table: `destinations`
- `id` UUID PK
- `name` text unique
- `url` text
- `created_at` timestamptz

Seed:
- one default destination pointing at downstream-sim `/work`

### Table: `events`
- `id` UUID PK
- `destination_id` UUID FK
- `source` text (low-card: e.g. "demo", "user", "loadgen")
- `payload` jsonb
- `headers` jsonb (for trace context, request id, etc.)
- `status` text enum-like: `PENDING|DELIVERING|SCHEDULED|DELIVERED|FAILED`
- `created_at` timestamptz
- `updated_at` timestamptz
- `available_at` timestamptz (default now)
- `next_attempt_at` timestamptz nullable
- `attempt_count` int default 0
- `last_attempt_at` timestamptz nullable
- `last_error_class` text nullable
- `last_error_summary` text nullable
- `terminal_stop_reason` text nullable (only when FAILED)
- leasing:
  - `lease_owner` text nullable
  - `lease_expires_at` timestamptz nullable

Indexes:
- `(status, next_attempt_at)`
- `(lease_expires_at)`
- `(destination_id, status)`

## dispatcher-api endpoints (required)
1. `POST /events`
   - body:
     ```
     {
       "source": "demo",
       "destination": "default" | "<destination name>",
       "payload": {...},
       "headers": {...}    // optional
     }
     ```
   - response:
     ```
     { "id": "<uuid>", "status": "PENDING" }
     ```

2. `GET /events/{id}`
   - returns the event row (redacted payload optional)

3. `GET /destinations`
4. `POST /destinations` (optional in this milestone; OK to add now if easy)

## Implementation steps

### Step 1 — SQLAlchemy models
Create:
```
src/rrlab/dispatcher_api/
  db.py
  models.py
  repo.py
  routes.py
  main.py
migrations/
  env.py
  versions/<rev>_init_schema.py
```

Use SQLAlchemy 2.0 style.

### Step 2 — DB session management
`db.py`:
- `engine = create_engine(settings.postgres_dsn, pool_pre_ping=True)`
- `SessionLocal = sessionmaker(..., autocommit=False, autoflush=False)`
- context manager `db_session()` yields session and commits/rolls back

### Step 3 — Repo layer (simple CRUD)
`repo.py` functions:
- `get_or_create_default_destination(session) -> Destination`
- `create_event(session, ...) -> Event`
- `get_event(session, event_id) -> Event | None`
- `list_destinations(session) -> list[Destination]`

### Step 4 — Dispatcher routes
`routes.py`:
- implement endpoints using repo functions
- validate destination name; 404 if not found
- for `headers`, accept dict[str, str] only

### Step 5 — Compose integration
- ensure dispatcher-api can connect to postgres using container hostname `postgres`
- add `depends_on` postgres health

### Step 6 — Tests
- Use a test database strategy:
  - simplest for lab: run tests against a local ephemeral sqlite? (NOT recommended because JSONB/UUID differ)
  - preferred: use `pytest` fixture that spins up a postgres container (heavy) OR run integration tests in CI with service postgres.
For this milestone plan, implement **unit tests** for Pydantic request parsing and repo logic with sqlite is acceptable, but mark integration tests TODO.

Minimum tests required:
- `tests/test_dispatcher_ingest_smoke.py`:
  - monkeypatch repo to avoid DB and confirm handler returns proper response.

(You will add real DB tests later once schema is stable.)

## Acceptance criteria
1. `alembic upgrade head` works in the dispatcher container at startup (or via make target).
2. `POST /events` returns an id and status `PENDING`.
3. `GET /events/{id}` returns the created event.
4. Default destination exists and points at downstream-sim.

## Pitfalls
- Don’t store Python exceptions in DB; store redress enums as strings later.
- Keep status values simple and stable.

## Suggested commit message
`M04: add dispatcher schema + ingest API (events + destinations)`
