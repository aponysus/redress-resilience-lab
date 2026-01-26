import httpx
from redress import SleepDecision

from rrlab.common.config import load_settings
from rrlab.proxy_api.policy import build_policy


def test_policy_retries_result(monkeypatch) -> None:
    responses = [
        httpx.Response(429, headers={"Retry-After": "1"}, json={"ok": False}),
        httpx.Response(200, json={"ok": True}),
    ]

    def do_call() -> httpx.Response:
        return responses.pop(0)

    monkeypatch.setattr("redress.policy.retry_helpers.time.sleep", lambda _: None)

    policy = build_policy(load_settings())
    result = policy.call(
        do_call,
        sleep=lambda ctx, sleep_s: SleepDecision.SLEEP,
        operation="proxy.call",
    )

    assert result.status_code == 200
    assert responses == []
