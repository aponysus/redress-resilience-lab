from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RRLAB_", case_sensitive=False)

    log_level: str = "INFO"
    postgres_dsn: str = "postgresql+psycopg://rrlab:rrlab@postgres:5432/rrlab"
    downstream_base_url: str = "http://downstream-sim:8082"
    otel_exporter_otlp_endpoint: str = "otel-collector:4317"
    otel_exporter_otlp_insecure: bool = True
    service_name_prefix: str = "rrlab"
    breaker_failure_threshold: int = 5
    breaker_window_s: float = 30.0
    breaker_recovery_timeout_s: float = 15.0
    proxy_retry_deadline_s: float = 20.0
    proxy_retry_max_attempts: int = 4
    proxy_retry_max_unknown_attempts: int = 2
    worker_sleep_mode: str = "defer"
    worker_poll_interval_s: float = 1.0
    worker_batch_size: int = 10
    worker_lease_seconds: int = 30
    worker_request_timeout_s: float = 5.0
    worker_retry_deadline_s: float = 30.0
    worker_retry_max_attempts: int = 6
    worker_retry_max_unknown_attempts: int = 2


@lru_cache
def load_settings() -> Settings:
    return Settings()
