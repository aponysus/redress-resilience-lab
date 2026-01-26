from prometheus_client import Counter, Histogram

DOWNSTREAM_REQUESTS = Counter(
    "rrlab_downstream_requests_total",
    "Downstream simulated requests by profile, route, and status code.",
    ["profile", "route", "status_code"],
)

DOWNSTREAM_LATENCY = Histogram(
    "rrlab_downstream_latency_seconds",
    "Downstream simulated request latency in seconds by profile and route.",
    ["profile", "route"],
)


def record_downstream_request(
    profile: str,
    route: str,
    status_code: int,
    duration_s: float,
) -> None:
    DOWNSTREAM_REQUESTS.labels(
        profile=profile,
        route=route,
        status_code=str(status_code),
    ).inc()
    DOWNSTREAM_LATENCY.labels(profile=profile, route=route).observe(duration_s)
