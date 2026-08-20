from functools import lru_cache

from pydantic import Field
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
    cors_origins: str = "http://localhost:5173,http://localhost:8080"
    auth_dev_code: str | None = None
    demo_owner_username: str = "admin"
    demo_owner_password: str = "AllWashing123!"
    access_token_minutes: int = 15
    refresh_token_days: int = 30

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def is_production(self) -> bool:
        return self.env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
