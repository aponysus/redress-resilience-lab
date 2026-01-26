from rrlab.scenario import demos


def test_demo_retry_after(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    def fake_post_json(url: str, body: dict) -> object:
        calls.append((url, body))
        if url.endswith("/admin/profile"):
            return {"profile": {"name": "rate_limit"}}
        if url.endswith("/proxy/call"):
            return {"status_code": 200}
        raise AssertionError(f"unexpected url: {url}")

    monkeypatch.setattr(demos.http, "post_json", fake_post_json)

    ctx = demos.DemoContext(
        downstream_url=demos.DEFAULT_DOWNSTREAM_URL,
        dispatcher_url=demos.DEFAULT_DISPATCHER_URL,
        proxy_url=demos.DEFAULT_PROXY_URL,
        grafana_url=demos.DEFAULT_GRAFANA_URL,
        poll_interval_s=1.0,
        poll_timeout_s=5.0,
        breaker_recovery_timeout_s=1.0,
    )
    result = demos.demo_retry_after(ctx)
    assert result.name == "retry-after"
    assert any("/proxy/call" in link for link in result.links)
    assert len(calls) == 2


def test_demo_defer(monkeypatch) -> None:
    event_id = "event-123"

    def fake_post_json(url: str, body: dict) -> object:
        if url.endswith("/admin/profile"):
            return {"profile": {"name": "fail_first_n_then_ok"}}
        if url.endswith("/events"):
            return {"id": event_id, "status": "PENDING"}
        raise AssertionError(f"unexpected url: {url}")

    def fake_get_json(url: str) -> object:
        if url.endswith(f"/events/{event_id}"):
            return {"id": event_id, "status": "DELIVERED", "attempt_count": 2}
        raise AssertionError(f"unexpected url: {url}")

    monkeypatch.setattr(demos.http, "post_json", fake_post_json)
    monkeypatch.setattr(demos.http, "get_json", fake_get_json)

    ctx = demos.DemoContext(
        downstream_url=demos.DEFAULT_DOWNSTREAM_URL,
        dispatcher_url=demos.DEFAULT_DISPATCHER_URL,
        proxy_url=demos.DEFAULT_PROXY_URL,
        grafana_url=demos.DEFAULT_GRAFANA_URL,
        poll_interval_s=1.0,
        poll_timeout_s=5.0,
        breaker_recovery_timeout_s=1.0,
    )
    result = demos.demo_defer(ctx)
    assert result.name == "defer"
    assert any("/timeline" in link for link in result.links)
