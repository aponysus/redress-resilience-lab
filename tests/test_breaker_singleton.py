from rrlab.common.config import load_settings
from rrlab.proxy_api import policy as proxy_policy
from rrlab.worker import policy as worker_policy


def test_proxy_breaker_singleton() -> None:
    settings = load_settings()
    first = proxy_policy.build_policy(settings).circuit_breaker
    second = proxy_policy.build_policy(settings).circuit_breaker
    assert first is second


def test_worker_breaker_singleton() -> None:
    settings = load_settings()
    first = worker_policy.build_policy(settings).circuit_breaker
    second = worker_policy.build_policy(settings).circuit_breaker
    assert first is second


def test_breaker_instances_are_isolated() -> None:
    settings = load_settings()
    proxy_breaker = proxy_policy.build_policy(settings).circuit_breaker
    worker_breaker = worker_policy.build_policy(settings).circuit_breaker
    assert proxy_breaker is not worker_breaker
