# Redress Resilience Lab — Top-Level Plan

This repo is a **reference stack** to showcase **redress v1.1.0** in two places people actually need resilience:

1) **Request path** (FastAPI proxy calling a downstream)  
2) **Durable worker path** (DB-backed delivery queue with crash-proof retry scheduling)

The design goal is not “a cute demo”; it’s **repeatable, observable, and hard to fake** without redress’s current primitives:
- `Policy`/`Retry` unification
- result-based retries (`result_classifier`)
- classification context (`Classification.retry_after_s`)
- strategy selection with `retry_after_or(...)`
- circuit breaker integrated into `Policy`
- structured outcomes via `execute()` (`RetryOutcome`)
- sleep handling with **`SleepDecision.DEFER`** (durable scheduling)
- cooperative abort (`abort_if`)
- stable observability (`EventName`, `StopReason`) and hook semantics

---

## Success criteria

A new user can clone the repo and within 10 minutes:

1) `make up:obs`
2) Run **three golden demos**:
   - `rrlab demo retry-after`
   - `rrlab demo defer-crashproof`
   - `rrlab demo breaker`
3) Open Grafana and see:
   - retries + sleep distributions
   - scheduled vs due queue movement
   - breaker lifecycle (open/reject/close)
4) Use dispatcher admin endpoints to view a single event’s attempt timeline.

If those work reliably, the lab is “done”.

---

## Repo structure

Use a single Python project at repo root with `src/` layout.

### Python modules
```
src/rrlab/
  common/               # config, logging, metrics, tracing (shared)
  downstream_sim/       # deterministic chaos service
  proxy_api/            # request-path showcase
  dispatcher_api/       # durable ingest/admin API
  worker/               # durable delivery worker using execute+DEFER
  scenario/             # CLI that runs demos (rrlab demo ...)
tests/
infra/local/            # prometheus, grafana provisioning, otel collector, tempo
infra/aws/              # (later) terraform deployment
```

### Compose ports (fixed, documented)
- dispatcher-api: `http://localhost:8080`
- proxy-api: `http://localhost:8081`
- downstream-sim: `http://localhost:8082`
- Grafana: `http://localhost:3000`
- Prometheus: `http://localhost:9090`

---

## Workflow

### Local dev (docker-required)
- `make up` → starts core services (postgres, downstream, APIs, worker)
- `make up:obs` → starts core + observability (prom, grafana, tempo, otel-collector)
- `make down` → stops and removes volumes
- `make logs` → tails logs
- `make test` / `make lint` / `make format`

### Demos
Demos are executed via the CLI:
- `rrlab demo retry-after`
- `rrlab demo defer`
- `rrlab demo defer-crashproof`
- `rrlab demo breaker`
- `rrlab demo abort`
- `rrlab demo timeline`
- (optional advanced) `rrlab demo no-strategy`, `per-class-zero`, `hook-failure`, `load`

The CLI is responsible for:
- setting downstream-sim behavior
- generating traffic / ingesting events
- controlling worker container when needed (crashproof demo)
- printing “what to look at” hints (dashboards + URLs)

---

## Guardrails (do not violate)

### Metrics cardinality rules
- **Never** label Prometheus metrics with:
  - event IDs
  - full URLs
  - payload hashes
  - exception messages
- Labels must remain low-card:
  - `service`, `operation`, `event`, `class`, `stop_reason`, `cause`, `state` (small enums/strings)

### Stable operation naming
Define operation names once and keep them stable:
- `proxy.call`
- `dispatcher.ingest`
- `worker.deliver`
- `worker.claim`
- `downstream.work`

### Durable scheduling rule (critical)
For worker retries, **scheduling persistence happens inside the sleep handler**:
- compute `next_attempt_at`
- persist it
- return `SleepDecision.DEFER`

Do *not* “persist after execute returns” as the primary mechanism; that loses crash-proof behavior.

### Deterministic downstream behavior
Do not rely on random chaos for core demos. Each demo must be reproducible.

---

## Milestone plan (overview)

Each milestone below corresponds to a separate prescriptive implementation doc (one per milestone).
Recommended location in the repo: `plans/milestones/`.

**Milestones**
- **M00** — Repo scaffold + tooling (docker-first)
- **M01** — Observability baseline (Prometheus + Grafana + Tempo + OTEL)
- **M02** — downstream-sim deterministic chaos
- **M03** — proxy-api request-path showcase using redress
- **M04** — Postgres schema + dispatcher ingest/admin basics
- **M05** — worker durable delivery using `execute()` + `SleepDecision.DEFER`
- **M06** — attempts persistence + `/timeline` endpoints
- **M07** — circuit breaker demo end-to-end
- **M08** — scenario runner CLI
- **M09** — polished dashboards
- **M10** — docs (architecture + demos + dashboard map)
- **M11** — AWS deployment (terraform, ECS, RDS)

---

## Suggested sequencing and “demo readiness” gates

This is how you keep the project feeling good at every stage.

### Gate A — “stack boots”
After **M00**:
- compose up works
- health endpoints work
- lint/test works

### Gate B — “you can see something”
After **M01**:
- Prometheus targets all UP
- traces visible in Tempo

### Gate C — “first redress win”
After **M03**:
- `rrlab demo retry-after` works
- retry sleep distribution is visible

### Gate D — “the killer feature”
After **M05**:
- `rrlab demo defer` works (scheduled retry)
- `rrlab demo defer-crashproof` can be implemented next milestone(s)

### Gate E — “operators can explain a failure”
After **M06**:
- timeline endpoints show what happened
- attempt logs don’t require reading raw container logs

### Gate F — “breaker is obvious”
After **M07**:
- breaker lifecycle shows up in dashboards and in timeline summaries

### Gate G — “product experience”
After **M08 + M09 + M10**:
- demos are one-liners
- dashboards tell the story
- docs explain everything

---

## Risks and tricky parts (plan for them)
1) **Postgres leasing query**
   - Use `FOR UPDATE SKIP LOCKED` to avoid double-claim.
2) **Disconnect simulation**
   - `StreamingResponse` that raises mid-stream is usually the most reliable.
3) **Crash-proof DEFER**
   - Must persist schedule inside sleep callback.
4) **Grafana provisioning**
   - Keep provisioning simple and deterministic; dashboards stored as JSON in repo.
5) **OTEL “nothing shows up”**
   - Provide a `/debug/trace` endpoint early to prove wiring.

---

## Deliverable checklist for “v1 lab release”
A “v1” release should include:
- `make up:obs` works from scratch
- golden demos:
  - retry-after
  - defer-crashproof
  - breaker
- “Overview” dashboard shows:
  - retries
  - sleeps
  - stop reasons
  - breaker lifecycle
  - queue scheduled vs due
- `/events/{id}/timeline` tells the story for one event

---

## Recommended files to include at repo root
- `README.md` (quickstart + demo table)
- `docs/architecture.md`
- `docs/demos.md`
- `docs/dashboards.md`
- `docs/troubleshooting.md`
