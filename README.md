# Redress Resilience Lab

This repo is a reference stack for demonstrating redress v1.1.0 in a request proxy path and a durable worker path.

## Quickstart

1) Copy env defaults:

```
cp .env.example .env
```

2) Boot the stack:

```
make up
```

3) Check health endpoints:

```
curl http://localhost:8082/health
curl http://localhost:8081/health
curl http://localhost:8080/health
```

## Services

- downstream-sim: http://localhost:8082
- proxy-api: http://localhost:8081
- dispatcher-api: http://localhost:8080

## Grafana dashboards

Boot with `make up:obs`, then open http://localhost:3000.

Dashboards:
- RRLab Overview
- RRLab Worker / Queue
- RRLab Proxy API
- RRLab Smoke

Demo mapping:
- `rrlab demo retry-after`: RRLab Overview (Retries, Sleep), RRLab Proxy API (Retries, Latency)
- `rrlab demo defer` and `rrlab demo defer-crashproof`: RRLab Worker / Queue (Queue, Delivery)
- `rrlab demo breaker`: RRLab Overview (Breaker Events), RRLab Proxy API (Request Rate, Retries)
- `rrlab demo abort`: RRLab Worker / Queue (Leases), RRLab Overview (Stop Reasons)
- `rrlab demo timeline`: RRLab Worker / Queue (Delivery), RRLab Overview (Stop Reasons)
- `rrlab demo load`: RRLab Proxy API (Request Rate, Latency)

## Local development

- `make lint`
- `make format`
- `make test`

If you run tooling locally, install `uv` first:

```
pip install uv
```
