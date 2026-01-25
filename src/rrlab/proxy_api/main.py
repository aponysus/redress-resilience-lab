import httpx
from fastapi import FastAPI

from rrlab import __version__
from rrlab.common.config import load_settings
from rrlab.common.logging import configure_logging
from rrlab.common.metrics import mount_metrics
from rrlab.common.tracing import (
    build_service_name,
    configure_tracing,
    instrument_fastapi,
    instrument_httpx,
)

SERVICE_NAME = "proxy-api"

settings = load_settings()
configure_logging(SERVICE_NAME, settings.log_level)
configure_tracing(
    build_service_name(settings.service_name_prefix, SERVICE_NAME),
    settings.otel_exporter_otlp_endpoint,
    settings.otel_exporter_otlp_insecure,
)
instrument_httpx()

app = FastAPI(title="RRLab Proxy API", version=__version__)
instrument_fastapi(app)
mount_metrics(app, SERVICE_NAME)


@app.get("/")
def root() -> dict[str, str]:
    return {"service": SERVICE_NAME, "version": __version__}


@app.get("/health")
def health() -> dict[str, object]:
    return {"ok": True, "service": SERVICE_NAME}


@app.get("/debug/trace")
async def debug_trace() -> dict[str, object]:
    async with httpx.AsyncClient() as client:
        response = await client.get(f"{settings.downstream_base_url}/health")
    return {
        "ok": True,
        "downstream_status": response.status_code,
        "downstream_body": response.json(),
    }
