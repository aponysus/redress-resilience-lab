# Demo index

Run demos with:

```
uv run rrlab demo <name> [--mode redress|naive|compare]
```

If you prefer Make:

```
make demo NAME=<name>
```

Compare mode is supported for: retry-after, defer-crashproof, breaker.

Optional volume flags:
- `retry-after --count N`
- `breaker --count N`

Demos:
- [retry-after](demos/retry-after.md): cooperative backoff with Retry-After
- [defer](demos/defer.md): durable retries for one event
- [defer-crashproof](demos/defer-crashproof.md): crash-proof scheduling
- [breaker](demos/breaker.md): circuit breaker lifecycle
- [abort](demos/abort.md): cooperative abort and lease release
- [timeline](demos/timeline.md): clear attempt history
- [load](demos/load.md): steady proxy traffic
