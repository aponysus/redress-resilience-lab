# Milestone 10 — Docs (architecture + demos + dashboard map)

## Goal
Turn the repo into something a stranger can understand quickly:
- architecture diagram and key concepts
- demo walkthroughs with expected outcomes
- dashboard panel guide

## Non-goals
- Marketing site
- Deep redress documentation (link to upstream instead)

## Required docs files
Create:
```
docs/
  architecture.md
  demos.md
  dashboards.md
  troubleshooting.md
```

Update `README.md` to link them.

## Content requirements (prescriptive)

### `docs/architecture.md`
Must include:
- diagram (ASCII is fine)
- explanation of:
  - request-path demo (proxy-api)
  - durable delivery demo (dispatcher + worker)
  - downstream-sim deterministic chaos
  - why DEFER scheduling is crash-proof
- data model overview (events + attempts)
- explanation of circuit breaker placement

### `docs/demos.md`
For each demo:
- purpose (what redress feature it proves)
- exact command
- what to watch in:
  - dispatcher-api endpoints
  - Grafana dashboard/panels
- expected redress events and stop reasons (names as strings)
- expected timeline shape (attempts)

### `docs/dashboards.md`
- list dashboards
- for each dashboard: section-by-section description
- for key panels: include PromQL query

### `docs/troubleshooting.md`
Include:
- “Prometheus target down” checklist
- “No traces in Tempo” checklist
- “Worker not delivering events” checklist (leases, due query, next_attempt_at)
- “Breaker never opens” checklist (singleton breaker, classifier marks 500 retryable)

## Acceptance criteria
1. README points to docs and has a 5-minute quickstart.
2. A user can run 3 demos successfully following docs only.
3. Troubleshooting covers the top failure modes.

## Suggested commit message
`M10: add architecture + demos + dashboards + troubleshooting docs`
