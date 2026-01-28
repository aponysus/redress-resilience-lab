# Redress Resilience Lab

This repo is a reference stack for demonstrating redress v1.1.0 in a request
proxy path and a durable worker path.

## 5-minute quickstart

1) Copy env defaults:

```
cp .env.example .env
```

2) Boot the stack:

```
make up
```

`make up` runs database migrations automatically.

3) (Optional) Boot observability stack:

```
make up:obs
```

4) Check health endpoints:

```
curl http://localhost:8082/health
curl http://localhost:8081/health
curl http://localhost:8080/health
```

5) Run a demo:

```
uv run rrlab demo retry-after
```

6) Open Grafana:

```
http://localhost:3000
```

## Docs

- Tour: docs/tour.md
- Architecture: docs/architecture.md
- Demos index: docs/demos.md
- Dashboards: docs/dashboards.md
- Troubleshooting: docs/troubleshooting.md

## Services

- downstream-sim: http://localhost:8082
- proxy-api: http://localhost:8081
- dispatcher-api: http://localhost:8080

## Grafana dashboards

Boot with `make up:obs`, then open http://localhost:3000.

Dashboards:
- RRLab Tour
- RRLab Decisions
- RRLab Overview
- RRLab Worker / Queue
- RRLab Proxy API

## Local development

- `make lint`
- `make format`
- `make test`

If you run tooling locally, install `uv` first:

```
pip install uv
```
