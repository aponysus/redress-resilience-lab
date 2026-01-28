# load

Purpose: generate steady proxy traffic.

Command:
- redress: `uv run rrlab demo load --seconds 30 --rps 10`

Watch:
- Filters: scenario=load, mode=redress
- Dashboard: RRLab Proxy API -> Proxy Request Rate
- Dashboard: RRLab Proxy API -> Proxy Latency p50/p95

Expected:
- steady request rate
- latency reflects downstream baseline
