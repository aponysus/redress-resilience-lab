# defer-crashproof

Purpose: prove DEFER scheduling survives a worker restart.

Commands:
- redress: `uv run rrlab demo defer-crashproof`
- naive: `uv run rrlab demo defer-crashproof --mode naive`
- compare: `uv run rrlab demo defer-crashproof --mode compare`

This demo hard-crashes the worker with SIGKILL to avoid graceful shutdown semantics.

Watch:
- Filters: scenario=defer-crashproof, mode=redress|naive
- Dashboard: RRLab Worker / Queue -> Due vs Scheduled
- Dashboard: RRLab Decisions -> Sleep p50/p95 by Class
- Event and timeline URLs are printed by the CLI

Expected:
- redress: event stays SCHEDULED while worker is stopped and waits for next_attempt_at
- naive: crash loses the in-memory sleep; retry timing follows lease expiry, not next_attempt_at
- both eventually deliver after downstream returns ok
