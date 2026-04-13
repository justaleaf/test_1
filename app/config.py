from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    api_key: str = "super-secret-api-key"
    database_url: str = (
        "postgresql+asyncpg://interview_user:interview_pass@localhost:5432/interview_db"
    )
    database_sync_url: str = (
        "postgresql+psycopg://interview_user:interview_pass@localhost:5432/interview_db"
    )
    rabbitmq_url: str = "amqp://guest:guest@localhost:5672/"
    outbox_poll_interval_seconds: float = 1.0
    webhook_timeout_seconds: float = 5.0

    model_config = SettingsConfigDict(extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
