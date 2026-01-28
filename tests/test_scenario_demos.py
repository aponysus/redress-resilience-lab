from rrlab.scenario import demos


def test_demo_retry_after(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    def fake_post_json(url: str, body: dict) -> object:
        calls.append((url, body))
        if url.endswith("/admin/profile"):
            return {"profile": {"name": "rate_limit_window"}}
        if url.endswith("/proxy/call"):
            return {"status_code": 200}
        raise AssertionError(f"unexpected url: {url}")

    def fake_post_json_allow_error(url: str, body: dict) -> tuple[int, object]:
        calls.append((url, body))
        if url.endswith("/admin/demo/start"):
            return 200, {"ok": True}
        if url.endswith("/admin/demo/phase"):
            return 200, {"ok": True}
        if url.endswith("/admin/demo/stop"):
            return 200, {"ok": True}
        if url.endswith("/admin/profile"):
            return 200, {"profile": {"name": "rate_limit_window"}}
        if url.endswith("/proxy/call"):
            return 200, {"status_code": 200}
        raise AssertionError(f"unexpected url: {url}")

    def fake_get_text(url: str) -> str:
        raise demos.http.HttpError(f"metrics unavailable: {url}")

    monkeypatch.setattr(demos.http, "post_json", fake_post_json)
    monkeypatch.setattr(demos.http, "post_json_allow_error", fake_post_json_allow_error)
    monkeypatch.setattr(demos.http, "get_text", fake_get_text)

    ctx = demos.DemoContext(
        downstream_url=demos.DEFAULT_DOWNSTREAM_URL,
        dispatcher_url=demos.DEFAULT_DISPATCHER_URL,
        proxy_url=demos.DEFAULT_PROXY_URL,
        grafana_url=demos.DEFAULT_GRAFANA_URL,
        poll_interval_s=1.0,
        poll_timeout_s=5.0,
        breaker_recovery_timeout_s=1.0,
    )
    result = demos.demo_retry_after(ctx, mode="redress", run_id="test-run")
    assert result.name == "retry-after"
    assert any("/proxy/call" in link for link in result.links)
    assert len(calls) == demos.DEFAULT_RETRY_AFTER_COUNT + 5


def test_demo_defer(monkeypatch) -> None:
    event_id = "event-123"

    def fake_post_json(url: str, body: dict) -> object:
        if url.endswith("/admin/profile"):
            return {"profile": {"name": "fail_first_n_then_ok"}}
        if url.endswith("/events"):
            return {"id": event_id, "status": "PENDING"}
        raise AssertionError(f"unexpected url: {url}")

    def fake_post_json_allow_error(url: str, body: dict) -> tuple[int, object]:
        if url.endswith("/admin/demo/start"):
            return 200, {"ok": True}
        if url.endswith("/admin/demo/phase"):
            return 200, {"ok": True}
        if url.endswith("/admin/demo/stop"):
            return 200, {"ok": True}
        raise AssertionError(f"unexpected url: {url}")

    def fake_get_text(url: str) -> str:
        raise demos.http.HttpError(f"metrics unavailable: {url}")

    def fake_get_json(url: str) -> object:
        if url.endswith(f"/events/{event_id}"):
            return {"id": event_id, "status": "DELIVERED", "attempt_count": 2}
        raise AssertionError(f"unexpected url: {url}")

    def fake_docker_compose(args: list[str], env: dict[str, str] | None = None) -> None:
        return None

    monkeypatch.setattr(demos.http, "post_json", fake_post_json)
    monkeypatch.setattr(demos.http, "post_json_allow_error", fake_post_json_allow_error)
    monkeypatch.setattr(demos.http, "get_text", fake_get_text)
    monkeypatch.setattr(demos.http, "get_json", fake_get_json)
    monkeypatch.setattr(demos, "docker_compose", fake_docker_compose)

    ctx = demos.DemoContext(
        downstream_url=demos.DEFAULT_DOWNSTREAM_URL,
        dispatcher_url=demos.DEFAULT_DISPATCHER_URL,
        proxy_url=demos.DEFAULT_PROXY_URL,
        grafana_url=demos.DEFAULT_GRAFANA_URL,
        poll_interval_s=1.0,
        poll_timeout_s=5.0,
        breaker_recovery_timeout_s=1.0,
    )
    result = demos.demo_defer(ctx, mode="redress", run_id="test-run")
    assert result.name == "defer"
    assert any("/timeline" in link for link in result.links)
