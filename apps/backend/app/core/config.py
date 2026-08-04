from functools import lru_cache

from pydantic import Field, model_validator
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
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    station_reservation_ttl_seconds: int = Field(default=120, ge=10, le=3600)
    payment_provider: str = "fake"
    allow_fake_payment_provider: bool = True
    payment_checkout_ttl_seconds: int = Field(default=600, ge=30, le=86_400)
    fake_payment_webhook_secret: str = "development-only-fake-webhook-secret"
    equipment_provider: str = "fake"
    equipment_command_ttl_seconds: int = Field(default=30, ge=5, le=3600)
    equipment_command_max_attempts: int = Field(default=3, ge=1, le=20)

    @model_validator(mode="after")
    def reject_fake_provider_in_production(self) -> "Settings":
        if self.is_production and (
            self.payment_provider.lower() == "fake" or self.allow_fake_payment_provider
        ):
            raise ValueError("FakePaymentProvider is forbidden in production")
        if self.payment_provider.lower() == "fake" and not self.allow_fake_payment_provider:
            raise ValueError("FakePaymentProvider must be explicitly enabled")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def is_production(self) -> bool:
        return self.env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
