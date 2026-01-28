# RRLab tour

This lab shows redress v1.1.0 decisions in two paths:
- request path (proxy-api -> downstream-sim)
- durable worker retries (dispatcher-api + worker + Postgres)

Decision flow (simplified):

```
attempt -> classify -> decision -> (retry | schedule | abort)
        -> persist (if scheduled) -> next attempt
```

Recommended sequence:

1. retry-after (cooperative backoff)
2. defer-crashproof (durable scheduling)
3. breaker (protect downstream + system)
4. abort + timeline (operational correctness)
5. load (steady-state behavior)

Use `--mode compare` when available to see redress vs naive side by side.

Jump to the demo index: [docs/demos.md](demos.md)
