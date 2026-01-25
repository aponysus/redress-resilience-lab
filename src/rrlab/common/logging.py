import logging


class ServiceNameFilter(logging.Filter):
    def __init__(self, service_name: str) -> None:
        super().__init__()
        self.service_name = service_name

    def filter(self, record: logging.LogRecord) -> bool:
        record.service = self.service_name
        return True


def configure_logging(service_name: str, log_level: str) -> None:
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s service=%(service)s %(message)s",
    )

    root = logging.getLogger()
    for handler in root.handlers:
        handler.filters = [
            existing
            for existing in handler.filters
            if not isinstance(existing, ServiceNameFilter)
        ]
        handler.addFilter(ServiceNameFilter(service_name))
