# Milestone 00 — Repo scaffold + tooling (docker-first)

## Goal
Create a brand-new repo that boots reliably in Docker, with a coherent Python package layout, clean dev tooling, and **stubbed services** that will be filled in later milestones.

By the end of this milestone, an implementer should be able to:
- clone the repo
- run `make up`
- hit `/health` on all services
- run `make lint` + `make test`

## Non-goals
- No real retry logic yet
- No real observability stack wiring yet (Prometheus/Grafana/Tempo containers may exist, but metrics/traces are not required to be meaningful yet)

## Repo identity (lock these in now)
- Repo name: `redress-resilience-lab`
- Python package: `rrlab`
- Compose project name: `rrlab`
- Service names (compose): `downstream-sim`, `proxy-api`, `dispatcher-api`, `worker`, `postgres`

## Outputs (must exist after this milestone)
### Top-level files
- `pyproject.toml` (uv-compatible)
- `uv.lock`
- `Dockerfile`
- `docker-compose.yml`
- `Makefile`
- `.env.example`
- `README.md`
- `.gitignore`
- `ruff.toml` (or `pyproject` ruff section)
- `pytest.ini` (or `pyproject` pytest section)
- (optional but recommended) `.pre-commit-config.yaml`
- (optional but recommended) `.github/workflows/ci.yml`

### Python source tree
Use a `src/` layout (required):

```
src/rrlab/
  __init__.py
  common/
    __init__.py
    config.py
  downstream_sim/
    __init__.py
    main.py
  proxy_api/
    __init__.py
    main.py
  dispatcher_api/
    __init__.py
    main.py
  worker/
    __init__.py
    main.py
tests/
  test_imports_smoke.py
```

### Docker entrypoints
All services must be runnable via `uvicorn` (FastAPI) or plain python module:
- downstream-sim: `uvicorn rrlab.downstream_sim.main:app`
- proxy-api: `uvicorn rrlab.proxy_api.main:app`
- dispatcher-api: `uvicorn rrlab.dispatcher_api.main:app`
- worker: `python -m rrlab.worker.main` (worker is *not* HTTP)

## Dependencies (pin now)
In `pyproject.toml`, add at least:
- `fastapi[standard]`
- `uvicorn`
- `httpx`
- `pydantic` (v2)
- `pydantic-settings`
- `sqlalchemy` (2.x)
- `psycopg` (or `psycopg[binary]`)
- `alembic`
- `redress==1.1.0` (explicitly)
- testing/dev:
  - `pytest`
  - `pytest-asyncio`
  - `ruff`
  - `mypy` (optional, but recommended)

Notes:
- Prefer `psycopg[binary]` to simplify local installs.
- Avoid extra dependency creep now.

## Required behavior (stubs)
Each FastAPI service must implement:
- `GET /health` returns `{ "ok": true, "service": "<name>" }`
- `GET /` returns a minimal info object with version and service name

The worker must:
- start, log “worker started”, then idle (sleep loop)
- respond to SIGTERM/SIGINT by cleanly exiting (no DB interactions required yet)

## Implementation steps (prescriptive)

### Step 1 — Create project skeleton
1. Create the `src/rrlab/...` tree exactly as above.
2. Add `__init__.py` files so imports work.
3. Implement stub FastAPI apps:
   - minimal `FastAPI(title=..., version=...)`
   - `/health` and `/` routes

### Step 2 — Config layer (minimal)
Create `src/rrlab/common/config.py`:
- `Settings(BaseSettings)` with:
  - `log_level: str = "INFO"`
  - `postgres_dsn: str = "postgresql+psycopg://rrlab:rrlab@postgres:5432/rrlab"`
  - `downstream_base_url: str = "http://downstream-sim:8082"`
- `load_settings()` cached loader.

Do not over-design; you’ll expand it later.

### Step 3 — Dockerfile (single image, multi-command)
Create one Dockerfile used by all Python services:
- Base: `python:3.12-slim`
- Install `uv` (recommended) OR pip install requirements.
- Copy `pyproject.toml` + `uv.lock`, sync deps.
- Copy source.
- Default CMD can be overridden by compose.

### Step 4 — docker-compose.yml (boot everything)
Compose requirements:
- `postgres` with:
  - user/pass/db all = `rrlab`
  - port 5432 exposed to host (optional)
  - healthcheck on `pg_isready`
- `downstream-sim` mapped to host `8082:8082`
- `proxy-api` mapped to host `8081:8081`
- `dispatcher-api` mapped to host `8080:8080`
- `worker` no ports
- all services depend on postgres health (except downstream-sim)

Environment:
- each Python service reads env vars for settings (use `.env` loaded by compose)
- set `PYTHONPATH=/app/src` in containers if needed (or install package)

### Step 5 — Makefile
Provide targets:
- `make up` → `docker compose up --build -d`
- `make down` → `docker compose down -v`
- `make logs` → tail logs
- `make ps` → list services
- `make lint` → `uv run ruff check .`
- `make format` → `uv run ruff format .`
- `make test` → `uv run pytest -q`

### Step 6 — Minimal tests
Add `tests/test_imports_smoke.py`:
- imports each app module and asserts `app` is defined for API services.

Add `tests/test_health_routes.py` (optional in M00):
- using `fastapi.testclient.TestClient`, call `/health` and assert.

### Step 7 — README and .env.example
README must include:
- prerequisites: Docker
- quickstart: `cp .env.example .env` then `make up`
- endpoints list
- how to run tests/lint locally with uv

`.env.example` must include:
- `RRLAB_LOG_LEVEL=INFO`
- `RRLAB_POSTGRES_DSN=postgresql+psycopg://rrlab:rrlab@postgres:5432/rrlab`
- `RRLAB_DOWNSTREAM_BASE_URL=http://downstream-sim:8082`

## Acceptance criteria (must be verifiable)
1. `make up` succeeds and containers are healthy.
2. `curl localhost:8082/health` returns ok + service name.
3. `curl localhost:8081/health` returns ok + service name.
4. `curl localhost:8080/health` returns ok + service name.
5. `make lint` passes.
6. `make test` passes.

## Common pitfalls (avoid)
- Don’t install deps in multiple images; keep a single image.
- Don’t hardcode localhost inside containers; use compose service names.
- Don’t add OTEL/Prometheus deps yet; keep it light.

## Suggested commit message
`M00: scaffold repo + docker compose + stub services`
