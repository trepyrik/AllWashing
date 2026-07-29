from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BACKEND_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "AllWashing API"
    env: str = "development"
    secret_key: str = Field(min_length=32)
    database_url: str = "postgresql+asyncpg://allwashing:change-me@localhost:5432/allwashing"
    redis_url: str = "redis://localhost:6379/0"
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:8080"]
    auth_dev_code: str | None = None
    access_token_minutes: int = 15
    refresh_token_days: int = 30

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.env.lower() == "production"


@lru_cache

def get_settings() -> Settings:
    return Settings()
