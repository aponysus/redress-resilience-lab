# defer

Purpose: show durable retries and timeline for a single event.

Command:
- redress: `uv run rrlab demo defer`

Watch:
- Filters: scenario=defer, mode=redress
- Dashboard: RRLab Worker / Queue -> Queue Depth by Status
- Dashboard: RRLab Decisions -> Decisions Over Time
- Event and timeline URLs are printed by the CLI

Expected:
- event is delivered after retries
- timeline shows a scheduled sleep with recorded attempt metadata
