# Milestone 08 — Scenario runner CLI (repeatable demos)

## Goal
Create a CLI that drives deterministic demo scenarios end-to-end, so a user can:
- run `make demo retry-after`
- run `make demo defer-crashproof`
- run `make demo breaker`
…and immediately see results in Grafana and via API calls.

This is the “UX multiplier” milestone.

## Non-goals
- Perfect CLI UX
- Cross-platform beyond Linux/macOS

## CLI shape (prescriptive)
Add a console script entrypoint:
- command: `rrlab`
- subcommands:
  - `rrlab demo retry-after`
  - `rrlab demo defer`
  - `rrlab demo defer-crashproof`
  - `rrlab demo breaker`
  - `rrlab demo abort`
  - `rrlab demo timeline`
  - `rrlab demo load --seconds 30 --rps 10`

Implement using `argparse` (keep deps minimal).

## Required behaviors (each demo)
All demos must:
- set downstream profile (via downstream-sim admin API)
- (if needed) call dispatcher to ingest events OR call proxy-api
- print:
  - the API URLs to inspect
  - the Grafana dashboard name + row hints (even if dashboards are basic now)

### Demo: retry-after
- set downstream profile to rate_limit
- call proxy-api `/proxy/call` 1–3 times
- print expected redress events: retry → success

### Demo: defer
- set downstream to fail_first_n_then_ok with N=2
- ingest one event
- wait until it is delivered
- print timeline URL: `/events/{id}/timeline`

### Demo: defer-crashproof
- set downstream to fail_first_n_then_ok with N large (e.g. 100)
- ingest one event
- wait until worker schedules it (poll event status)
- kill worker container (docker compose stop worker OR docker kill)
- restart worker
- assert no delivery occurs before next_attempt_at (poll attempts)
- print result summary

### Demo: breaker
- set downstream hard-fail
- generate burst to open breaker (proxy or worker)
- then set downstream ok and observe close

### Demo: abort
- ingest many failing events
- send SIGTERM to worker container
- verify leases are released and status isn’t stuck in DELIVERING

### Demo: timeline
- ingest event that retries at least once
- print timeline

## Implementation steps

### Step 1 — CLI module
Create:
```
src/rrlab/scenario/
  __init__.py
  cli.py
  http.py
  demos.py
```

`http.py`:
- thin wrapper around `httpx` with timeouts and helper:
  - `post_json(url, body)`
  - `get_json(url)`

`demos.py`:
- implement each demo as a function returning a structured result dict

`cli.py`:
- parse args, call demos, pretty-print output

### Step 2 — Makefile integration
Add targets:
- `make demo NAME=retry-after` or `make demo retry-after`
- `make demo` calls `docker compose up -d` if not running? (optional)
- simplest: assume stack is up

### Step 3 — Container control (for crashproof demo)
Implement a helper that shells out to docker:
- `subprocess.run(["docker", "compose", "kill", "worker"])` etc
- document requirement: docker CLI available

### Step 4 — Tests
- unit test argument parsing (light)
- unit test demo functions using mocked http calls

## Acceptance criteria
1. Running `rrlab demo retry-after` completes without manual steps and prints useful links.
2. `rrlab demo defer-crashproof` demonstrates scheduled retry survives worker restart.
3. CLI uses only stable URLs (localhost ports) and works with docker-compose.

## Pitfalls
- Don’t require reading logs; the CLI should guide the user.
- Don’t embed event IDs into metric labels; only print them to the console.

## Suggested commit message
`M08: add rrlab CLI scenario runner for repeatable demos`
