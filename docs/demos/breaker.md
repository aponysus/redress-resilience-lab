# breaker

Purpose: prove the circuit breaker lifecycle (open, reject, recover).

Commands:
- redress: `uv run rrlab demo breaker`
- naive: `uv run rrlab demo breaker --mode naive`
- compare: `uv run rrlab demo breaker --mode compare`
- more volume: `uv run rrlab demo breaker --count 100` (default is 50)

Watch:
- Filters: scenario=breaker, mode=redress|naive
- Dashboard: RRLab Tour -> Breaker Rejects by Mode
- Dashboard: RRLab Decisions -> Breaker Lifecycle
- Redress/compare modes print event URLs (naive mode does not create events)

Expected:
- redress shows circuit_opened, circuit_rejected, circuit_closed events
- naive keeps failing without protection
