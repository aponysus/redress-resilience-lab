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
from rrlab.dispatcher_api.routes import router as dispatcher_router

SERVICE_NAME = "dispatcher-api"

settings = load_settings()
configure_logging(SERVICE_NAME, settings.log_level)
configure_tracing(
    build_service_name(settings.service_name_prefix, SERVICE_NAME),
    settings.otel_exporter_otlp_endpoint,
    settings.otel_exporter_otlp_insecure,
)
instrument_httpx()

app = FastAPI(title="RRLab Dispatcher API", version=__version__)
instrument_fastapi(app)
mount_metrics(app, SERVICE_NAME)
app.include_router(dispatcher_router)


@app.get("/")
def root() -> dict[str, str]:
    return {"service": SERVICE_NAME, "version": __version__}


@app.get("/health")
def health() -> dict[str, object]:
    return {"ok": True, "service": SERVICE_NAME}
