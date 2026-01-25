import logging
import signal
import time

from rrlab.common.config import load_settings

logger = logging.getLogger(__name__)

shutdown_requested = False


def _handle_signal(signum: int, _frame: object | None) -> None:
    global shutdown_requested
    logger.info("worker shutdown signal received", extra={"signal": signum})
    shutdown_requested = True


def main() -> None:
    settings = load_settings()
    logging.basicConfig(level=settings.log_level)

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info("worker started")
    while not shutdown_requested:
        time.sleep(1)

    logger.info("worker stopped")


if __name__ == "__main__":
    main()
