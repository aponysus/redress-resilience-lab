# abort

Purpose: show cooperative abort and lease release on SIGTERM.

Command:
- redress: `uv run rrlab demo abort`

Watch:
- Filters: scenario=abort, mode=redress
- Dashboard: RRLab Worker / Queue -> Leases Expiring / Stuck
- Dashboard: RRLab Decisions -> Decisions Over Time
- Event URLs are printed by the CLI

Expected:
- worker releases leases after SIGTERM
- events return to PENDING and can be reprocessed
