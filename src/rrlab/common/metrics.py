import time

from fastapi import FastAPI, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Histogram,
    generate_latest,
    start_http_server,
)

REQUEST_COUNT = Counter(
    "rrlab_http_requests_total",
    "HTTP requests by service, method, path template, and status code.",
    ["service", "method", "path_template", "status_code"],
)

REQUEST_DURATION = Histogram(
    "rrlab_http_request_duration_seconds",
    "HTTP request duration in seconds by service, method, and path template.",
    ["service", "method", "path_template"],
)


def mount_metrics(app: FastAPI, service_name: str) -> None:
    @app.get("/metrics")
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.middleware("http")
    async def record_metrics(request: Request, call_next):
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            path_template = getattr(route, "path", "unknown")
            duration = time.perf_counter() - start

            REQUEST_COUNT.labels(
                service=service_name,
                method=request.method,
                path_template=path_template,
                status_code=str(status_code),
            ).inc()
            REQUEST_DURATION.labels(
                service=service_name,
                method=request.method,
                path_template=path_template,
            ).observe(duration)


def start_metrics_server(port: int) -> None:
    start_http_server(port)
