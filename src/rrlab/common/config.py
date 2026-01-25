from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RRLAB_", case_sensitive=False)

    log_level: str = "INFO"
    postgres_dsn: str = "postgresql+psycopg://rrlab:rrlab@postgres:5432/rrlab"
    downstream_base_url: str = "http://downstream-sim:8082"


@lru_cache
def load_settings() -> Settings:
    return Settings()
