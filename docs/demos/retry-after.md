# retry-after

Purpose: prove Retry-After is honored and retries are cooperative.

Commands:
- redress: `uv run rrlab demo retry-after`
- naive: `uv run rrlab demo retry-after --mode naive`
- compare: `uv run rrlab demo retry-after --mode compare`
- more volume: `uv run rrlab demo retry-after --count 5` (default is 3 to stay under 60s)

Watch:
- Filters: scenario=retry-after, mode=redress|naive
- Dashboard: RRLab Tour -> Success Rate by Mode
- Dashboard: RRLab Decisions -> Retries by Class
- Proxy call URL is printed by the CLI

Expected:
- redress sleeps ~7s and then succeeds
- naive hammers 429s and does not honor Retry-After
