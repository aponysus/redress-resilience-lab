# timeline

Purpose: show a clean attempt history without chaos.

Command:
- redress: `uv run rrlab demo timeline`

Watch:
- Filters: scenario=timeline, mode=redress
- Dashboard: RRLab Worker / Queue -> Delivered vs Failed
- Dashboard: RRLab Decisions -> Retries by Class
- Event timeline URL is printed by the CLI

Expected:
- attempt 1 fails
- attempt 2 succeeds
