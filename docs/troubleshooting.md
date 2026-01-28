# Troubleshooting

## Prometheus target down

Checklist:
- `make up:obs` is running and Prometheus is healthy.
- Check http://localhost:9090/targets for scrape errors.
- Verify each service exposes /metrics:
  - http://localhost:8082/metrics
  - http://localhost:8081/metrics
  - http://localhost:8080/metrics
  - worker metrics at http://localhost:9100
- Confirm docker network reachability if you are running from inside containers.

## No traces in Tempo

Checklist:
- Grafana Explore uses the Tempo datasource.
- OTEL exporter endpoint is set to `otel-collector:4317` for gRPC.
- `docker compose --profile obs ps` shows tempo and otel-collector running.
- Call http://localhost:8081/debug/trace to force a trace.

## Worker not delivering events

Checklist:
- Check /events/{id}:
  - status should move from PENDING to SCHEDULED or DELIVERED.
  - next_attempt_at should be set when SCHEDULED.
- Check leases:
  - if status is DELIVERING, lease_owner and lease_expires_at should be set.
  - wait for lease_expires_at to pass, then ensure worker can re-claim.
- Confirm the worker is running:
  - `docker compose ps worker`
  - `docker compose logs -f worker`
- Ensure the attempts table exists (alembic migration applied).

## Breaker never opens

Checklist:
- Downstream profile is hard-fail (fail_first_n_then_ok with large N).
- classifier marks 5xx as retryable (ErrorClass.SERVER_ERROR).
- breaker is a singleton per service (not created per call).
- strategy includes SERVER_ERROR retries so failures count toward the breaker.
