from fastapi import FastAPI

from rrlab import __version__

SERVICE_NAME = "dispatcher-api"

app = FastAPI(title="RRLab Dispatcher API", version=__version__)


@app.get("/")
def root() -> dict[str, str]:
    return {"service": SERVICE_NAME, "version": __version__}


@app.get("/health")
def health() -> dict[str, object]:
    return {"ok": True, "service": SERVICE_NAME}
