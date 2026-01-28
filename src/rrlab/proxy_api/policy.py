from redress import CircuitBreaker, ErrorClass, Policy, Retry, decorrelated_jitter, retry_after_or

from rrlab.common.config import Settings
from rrlab.proxy_api.classify import classify_exception, classify_result

_BREAKER: CircuitBreaker | None = None


def build_policy(settings: Settings) -> Policy:
    retry = Retry(
        classifier=classify_exception,
        result_classifier=classify_result,
        strategies={
            ErrorClass.RATE_LIMIT: retry_after_or(decorrelated_jitter(base_s=0.5, max_s=10.0)),
            ErrorClass.SERVER_ERROR: decorrelated_jitter(base_s=0.2, max_s=3.0),
            ErrorClass.TRANSIENT: decorrelated_jitter(base_s=0.2, max_s=3.0),
            ErrorClass.UNKNOWN: decorrelated_jitter(base_s=0.2, max_s=3.0),
        },
        deadline_s=settings.proxy_retry_deadline_s,
        max_attempts=settings.proxy_retry_max_attempts,
        max_unknown_attempts=settings.proxy_retry_max_unknown_attempts,
    )

    return Policy(retry=retry, circuit_breaker=_get_breaker(settings))


def _get_breaker(settings: Settings) -> CircuitBreaker:
    global _BREAKER
    if _BREAKER is None:
        _BREAKER = CircuitBreaker(
            failure_threshold=settings.breaker_failure_threshold,
            window_s=settings.breaker_window_s,
            recovery_timeout_s=settings.breaker_recovery_timeout_s,
        )
    return _BREAKER
