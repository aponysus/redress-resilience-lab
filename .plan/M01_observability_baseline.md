# Milestone 01 — Observability baseline (Prometheus + Grafana + Tempo + OTEL)

## Goal
Stand up the observability stack and wire basic tracing + metrics across all services.

By the end:
- Prometheus scrapes each service’s `/metrics`
- Grafana is pre-provisioned with:
  - Prometheus datasource
  - Tempo datasource
  - a simple “Smoke” dashboard
- OTEL traces from FastAPI services appear in Tempo

## Non-goals
- No fancy redress dashboards yet (that’s Milestone 09)
- No persistent business metrics yet beyond minimal counters/histograms

## Required containers (compose)
Add an `observability` profile (or separate `make up:obs` target) including:
- `prometheus` (host port 9090)
- `grafana` (host port 3000)
- `tempo` (host port 3200 or internal only; Grafana connects)
- `otel-collector` (receives OTLP)

## Required Python instrumentation (all services)
### Metrics
- Each FastAPI service must expose `GET /metrics` returning Prometheus text.
- The worker must also expose `/metrics` via a lightweight HTTP server on a dedicated port (e.g. 9100) OR expose no HTTP but pushgateway (avoid pushgateway; prefer pull).

### Tracing
- All FastAPI services must export OTLP traces to the collector.
- Worker tracing can be optional in this milestone, but recommended.

## Dependencies (add now)
In `pyproject.toml`, add:
- `prometheus-client`
- `opentelemetry-api`
- `opentelemetry-sdk`
- `opentelemetry-exporter-otlp`
- `opentelemetry-instrumentation-fastapi`
- `opentelemetry-instrumentation-httpx`

## Implementation steps (prescriptive)

### Step 1 — Add local infra configs
Create directory:
```
infra/local/
  prometheus.yml
  otel-collector.yml
  grafana/
    provisioning/
      datasources/
        datasources.yml
      dashboards/
        dashboards.yml
    dashboards/
      00_smoke.json
```

#### `infra/local/prometheus.yml`
- scrape jobs for:
  - proxy-api `proxy-api:8081/metrics`
  - dispatcher-api `dispatcher-api:8080/metrics`
  - downstream-sim `downstream-sim:8082/metrics`
  - worker `worker:9100/metrics` (if you implement worker metrics server)

Use 5s scrape interval for “lab feel”.

#### `infra/local/otel-collector.yml`
Minimal pipeline:
- receivers: `otlp` (grpc+http)
- exporters: `otlp` to Tempo (Tempo supports OTLP ingestion)
- service pipelines: traces only

#### Grafana provisioning
- Prometheus datasource points to `http://prometheus:9090`
- Tempo datasource points to `http://tempo:3200` (or Tempo’s internal address)
- Dashboards provisioning loads `infra/local/grafana/dashboards/*.json`

Smoke dashboard panels (minimal):
- `up` by job
- request count (you will add a counter in Step 3)
- trace explore link (Tempo datasource enabled)

### Step 2 — Update docker-compose.yml
Add services (under `profiles: ["obs"]`):
- prometheus with config volume from `infra/local/prometheus.yml`
- grafana with provisioning volumes
- tempo with config (default is fine; keep simple)
- otel-collector with config volume

Expose:
- prometheus 9090:9090
- grafana 3000:3000
- tempo optional (internal)

### Step 3 — Add `rrlab/common/observability` helpers
Create:
```
src/rrlab/common/
  logging.py
  metrics.py
  tracing.py
```

#### `logging.py`
- `configure_logging(service_name: str, log_level: str)`:
  - structured format (plain is fine, but include service field)
  - set root log level

#### `metrics.py`
- Create global Prometheus registry (default is fine)
- Define a minimal HTTP middleware for FastAPI:
  - counter: `rrlab_http_requests_total{service, method, path_template, status_code}`
  - histogram: `rrlab_http_request_duration_seconds{service, method, path_template}`
- Implement `mount_metrics(app: FastAPI)`:
  - add `/metrics`
  - add middleware (or dependency) recording metrics
- IMPORTANT: use “route template” not raw path to avoid high cardinality.
  - E.g. use `request.scope["route"].path` when available.

#### `tracing.py`
- `configure_tracing(service_name: str, otlp_endpoint: str)`:
  - set tracer provider
  - set resource `service.name`
  - OTLP exporter to collector
- `instrument_fastapi(app)`
  - use `FastAPIInstrumentor.instrument_app(app)`
- `instrument_httpx()`
  - enable httpx instrumentation globally

### Step 4 — Wire all FastAPI apps
In each service `main.py`:
- load settings
- call `configure_logging`
- call `configure_tracing`
- call `instrument_fastapi(app)`
- call `mount_metrics(app)`

Add env vars to `.env.example`:
- `RRLAB_OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317`
- `RRLAB_SERVICE_NAME_PREFIX=rrlab`

### Step 5 — Worker metrics server
Implement `rrlab.common.metrics.start_metrics_server(port: int)`:
- simplest: `prometheus_client.start_http_server(port)`
- worker calls it at startup and stays in the same process

Add to compose:
- worker exposes 9100 (container) → optional host mapping

### Step 6 — Validate traces
Create a “trace generator” endpoint (temporary) in proxy-api:
- `GET /debug/trace` which makes an httpx call to downstream-sim `/health`
- ensures:
  - trace spans exist for server + client

## Acceptance criteria
1. `make up` + `make up:obs` (or equivalent) starts everything.
2. Prometheus targets show all jobs as UP.
3. Grafana loads without manual datasource setup.
4. Hitting `GET /debug/trace` yields a trace visible in Tempo:
   - one server span (proxy-api)
   - one client span (httpx)
   - one downstream server span

## Pitfalls
- Don’t label metrics with full URLs or UUIDs.
- Don’t rely on Grafana UI clicks; provisioning must work from repo config.
- Keep Tempo config minimal; don’t introduce Loki yet.

## Suggested commit message
`M01: add Prometheus/Grafana/Tempo + basic OTEL tracing + /metrics`
