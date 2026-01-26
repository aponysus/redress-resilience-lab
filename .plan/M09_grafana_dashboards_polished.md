# Milestone 09 — Dashboards polished (Grafana)

## Goal
Ship dashboards that “tell the story” of redress:
- retries, sleeps, stop reasons
- breaker lifecycle
- queue status + durable scheduling
- delivery outcomes

This is the milestone where the repo becomes a compelling product demo.

## Non-goals
- Perfect aesthetic polish
- Advanced alerting

## Inputs
You already have:
- Prometheus scraping `/metrics`
- redress metrics hook exporting `rrlab_redress_events_total` and sleep histograms
- worker queue metrics + HTTP metrics

## Required dashboards (provisioned)
Create and provision 3 dashboards:

1. `RRLab Overview`
2. `RRLab Worker / Queue`
3. `RRLab Proxy API`

All must be provisioned via `infra/local/grafana/provisioning/dashboards/` (no manual clicks).

## Panel specifications (prescriptive)

### Dashboard 1: RRLab Overview
Panels:
1. **Redress events by service/event**
   - `sum by (service, event) (rate(rrlab_redress_events_total[1m]))`

2. **Terminal stop reasons**
   - `sum by (service, stop_reason) (increase(rrlab_redress_events_total{stop_reason!=""}[10m]))`

3. **Retries by class**
   - `sum by (class) (rate(rrlab_redress_events_total{event="retry"}[5m]))`

4. **Sleep p50/p95 by class**
   - `histogram_quantile(0.50, sum by (le, class) (rate(rrlab_redress_sleep_seconds_bucket[5m])))`
   - `histogram_quantile(0.95, sum by (le, class) (rate(rrlab_redress_sleep_seconds_bucket[5m])))`

5. **Breaker events**
   - `sum by (service, event) (rate(rrlab_redress_events_total{event=~"circuit_.*"}[1m]))`

### Dashboard 2: RRLab Worker / Queue
Panels:
1. **Queue depth by status**
   - `rrlab_queue_depth`

2. **Due vs scheduled**
   - `rrlab_queue_due_total`
   - `rrlab_queue_scheduled_total`

3. **Delivered vs failed (10m)**
   - `increase(rrlab_delivery_terminal_total[10m])` (you may need to add this metric)

4. **Delivery latency**
   - p50/p95 from `rrlab_delivery_latency_seconds_bucket`

5. **Leases expiring / stuck**
   - gauges you add in worker metrics (recommended):
     - `rrlab_leases_stuck_total`
     - `rrlab_leases_expiring_soon_total`

### Dashboard 3: RRLab Proxy API
Panels:
1. **Proxy request rate**
2. **Proxy latency**
3. **Proxy redress retries**
   - filter `service="proxy-api"`

## Implementation steps

### Step 1 — Ensure metrics exist
Before writing dashboards, confirm these exist in Prometheus:
- `rrlab_redress_events_total`
- `rrlab_redress_sleep_seconds_bucket`
- `rrlab_queue_depth`
If missing, implement them in code first.

### Step 2 — Create dashboard JSON
Store in:
- `infra/local/grafana/dashboards/10_overview.json`
- `infra/local/grafana/dashboards/20_worker.json`
- `infra/local/grafana/dashboards/30_proxy.json`

Use stable UIDs.

### Step 3 — Provisioning
Update:
- `infra/local/grafana/provisioning/dashboards/dashboards.yml`
- ensure dashboards auto-load on container start

### Step 4 — Links and docs
Update README:
- list dashboard names
- include “demo mapping” (which demo uses which dashboard row)

### Step 5 — Validate
- bring stack down/up, confirm dashboards persist

## Acceptance criteria
1. Dashboards appear automatically in Grafana after restart.
2. Running `rrlab demo retry-after` shows visible retry/sleep panels.
3. Running `rrlab demo defer-crashproof` shows queue scheduled vs due movement.
4. Running `rrlab demo breaker` shows breaker events.

## Pitfalls
- Avoid Grafana “mixed” datasources; keep it simple.
- Don’t use metrics that don’t exist; implement them first.

## Suggested commit message
`M09: add provisioned Grafana dashboards for redress + worker queue + proxy`
