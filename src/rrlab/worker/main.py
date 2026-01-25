import logging
import signal
import time

from rrlab.common.config import load_settings
from rrlab.common.logging import configure_logging
from rrlab.common.metrics import start_metrics_server
from rrlab.common.tracing import build_service_name, configure_tracing

logger = logging.getLogger(__name__)

SERVICE_NAME = "worker"
METRICS_PORT = 9100
shutdown_requested = False


def _handle_signal(signum: int, _frame: object | None) -> None:
    global shutdown_requested
    logger.info("worker shutdown signal received", extra={"signal": signum})
    shutdown_requested = True


def main() -> None:
    settings = load_settings()
    configure_logging(SERVICE_NAME, settings.log_level)
    configure_tracing(
        build_service_name(settings.service_name_prefix, SERVICE_NAME),
        settings.otel_exporter_otlp_endpoint,
        settings.otel_exporter_otlp_insecure,
    )

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    start_metrics_server(METRICS_PORT)
    logger.info("metrics server started", extra={"port": METRICS_PORT})
    logger.info("worker started")
    while not shutdown_requested:
        time.sleep(1)

    logger.info("worker stopped")


if __name__ == "__main__":
    main()
