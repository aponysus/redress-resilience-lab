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

## Local development

- `make lint`
- `make format`
- `make test`

If you run tooling locally, install `uv` first:

```
pip install uv
```
