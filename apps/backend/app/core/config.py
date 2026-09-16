from enum import StrEnum
from functools import lru_cache
from ipaddress import ip_address
from urllib.parse import urlsplit

from pydantic import AliasChoices, AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEVELOPMENT_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8080",
    "http://127.0.0.1:8080",
    "http://localhost:9191",
    "http://127.0.0.1:9191",
)


def _is_local_hostname(hostname: str | None) -> bool:
    if hostname is None or hostname.lower() == "localhost":
        return True
    try:
        return ip_address(hostname).is_loopback
    except ValueError:
        return False


class AppEnvironment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class PaymentProviderMode(StrEnum):
    SANDBOX = "sandbox"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BACKEND_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "AllWashing API"
    env: AppEnvironment = Field(
        default=AppEnvironment.DEVELOPMENT,
        validation_alias=AliasChoices("APP_ENV", "BACKEND_APP_ENV", "BACKEND_ENV", "env"),
    )
    build_version: str = Field(
        default="dev",
        validation_alias=AliasChoices("APP_VERSION", "BACKEND_APP_VERSION", "build_version"),
    )
    git_sha: str = Field(
        default="unknown",
        validation_alias=AliasChoices("GIT_SHA", "APP_GIT_SHA", "BACKEND_GIT_SHA", "git_sha"),
    )
    secret_key: SecretStr = Field(repr=False, exclude=True)
    database_url: str = "postgresql+asyncpg://allwashing:change-me@localhost:5432/allwashing"
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=200)
    db_pool_timeout_seconds: float = Field(default=30.0, gt=0, le=120)
    db_pool_recycle_seconds: int = Field(default=1800, ge=60, le=86_400)
    redis_url: str = "redis://localhost:6379/0"
    redis_connect_timeout_seconds: float = Field(default=3.0, gt=0, le=30)
    redis_socket_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    rate_limit_max_requests: int = Field(default=60, ge=1, le=10_000)
    trusted_proxy_ips: str = ""
    cors_origins: str = ""
    auth_dev_code: str | None = None
    dev_auth_diagnostics: bool = False
    staging_allow_fake_sms: bool = False
    staging_allow_fake_email: bool = False
    staging_non_payment_acceptance: bool = False
    staging_allow_fake_equipment: bool = False
    metrics_token: SecretStr | None = Field(default=None, repr=False, exclude=True)
    sms_provider: str = "fake"
    sms_primary_provider: str = "smsby"
    sms_secondary_provider: str | None = None
    sms_tertiary_provider: str | None = None
    sms_disabled_providers: str = ""
    sms_message_template: str = "Код AllWashing: {code}. Никому не сообщайте его."
    sms_http_timeout_seconds: float = Field(default=10.0, gt=0, le=30)
    sms_connect_timeout_seconds: float = Field(default=3.0, gt=0, le=15)
    smsby_api_url: AnyHttpUrl = AnyHttpUrl("https://app.sms.by/api/v1/sendQuickSMS")
    smsby_status_api_url: AnyHttpUrl = AnyHttpUrl("https://app.sms.by/api/v1/checkSMS")
    smsby_api_key: SecretStr | None = Field(default=None, repr=False, exclude=True)
    smsby_alphaname_id: str | None = None
    email_provider: str = "fake"
    email_dev_code: str | None = None
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: SecretStr | None = Field(default=None, repr=False, exclude=True)
    smtp_from_email: str | None = None
    smtp_from_name: str = "AllWashing"
    smtp_use_tls: bool = True
    account_public_base_url: AnyHttpUrl | None = None
    saved_cards_enabled: bool = False
    bepaid_card_on_file_enabled: bool = False
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    station_reservation_ttl_seconds: int = Field(default=120, ge=10, le=3600)

    payment_provider: str = "fake"
    payment_provider_mode: PaymentProviderMode = PaymentProviderMode.SANDBOX
    payment_return_base_url: AnyHttpUrl | None = None
    payment_webhook_base_url: AnyHttpUrl | None = None
    payment_http_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    payment_connect_timeout_seconds: float = Field(default=3.0, gt=0, le=30)
    payment_max_retries: int = Field(default=2, ge=0, le=5)
    payment_reconciliation_enabled: bool = True
    allow_fake_payment_provider: bool = True
    payment_checkout_ttl_seconds: int = Field(default=600, ge=30, le=86_400)
    payment_provider_api_key: SecretStr | None = Field(default=None, repr=False, exclude=True)
    payment_provider_webhook_secret: SecretStr | None = Field(
        default=None, repr=False, exclude=True
    )
    fake_payment_webhook_secret: SecretStr | None = Field(default=None, repr=False, exclude=True)
    bepaid_sandbox_credential_reference: str = "bepaid/sandbox/demo"
    bepaid_sandbox_shop_id: str | None = Field(
        default=None,
        repr=False,
        exclude=True,
        validation_alias=AliasChoices(
            "BEPAID_SANDBOX_SHOP_ID",
            "BACKEND_BEPAID_SANDBOX_SHOP_ID",
            "bepaid_sandbox_shop_id",
        ),
    )
    bepaid_sandbox_secret_key: SecretStr | None = Field(
        default=None,
        repr=False,
        exclude=True,
        validation_alias=AliasChoices(
            "BEPAID_SANDBOX_SECRET_KEY",
            "BACKEND_BEPAID_SANDBOX_SECRET_KEY",
            "bepaid_sandbox_secret_key",
        ),
    )
    bepaid_sandbox_public_key: str | None = Field(
        default=None,
        repr=False,
        exclude=True,
        validation_alias=AliasChoices(
            "BEPAID_SANDBOX_PUBLIC_KEY",
            "BACKEND_BEPAID_SANDBOX_PUBLIC_KEY",
            "bepaid_sandbox_public_key",
        ),
    )
    payment_webhook_max_body_bytes: int = Field(default=262_144, ge=1024, le=1_048_576)
    payment_settlement_batch_size: int = Field(default=100, ge=1, le=1000)
    payment_settlement_lease_seconds: int = Field(default=30, ge=5, le=3600)
    payment_settlement_max_attempts: int = Field(default=5, ge=1, le=20)
    payment_settlement_base_backoff_seconds: int = Field(default=5, ge=1, le=3600)
    payment_settlement_max_backoff_seconds: int = Field(default=300, ge=1, le=86_400)
    payment_settlement_idempotency_safety_seconds: int = Field(default=82_800, ge=60, le=86_400)
    payment_reconciliation_batch_size: int = Field(default=100, ge=1, le=1000)
    payment_reconciliation_lease_seconds: int = Field(default=30, ge=5, le=3600)
    payment_reconciliation_max_attempts: int = Field(default=12, ge=1, le=100)
    payment_reconciliation_base_backoff_seconds: int = Field(default=15, ge=1, le=3600)
    payment_reconciliation_max_backoff_seconds: int = Field(default=3600, ge=1, le=86_400)
    payment_reconciliation_max_age_seconds: int = Field(default=86_400, ge=60, le=604_800)
    wash_session_top_up_amounts_minor: str = "500,1000,1500,2000"

    equipment_provider: str = "fake"
    equipment_command_ttl_seconds: int = Field(default=30, ge=5, le=3600)
    equipment_command_max_attempts: int = Field(default=3, ge=1, le=20)
    equipment_command_claim_seconds: int = Field(default=30, ge=5, le=3600)
    equipment_gateway_url: AnyHttpUrl = AnyHttpUrl("http://wash-gateway:8100")
    equipment_gateway_id: str = "demo-gateway-1"
    equipment_gateway_auth_token: SecretStr | None = Field(default=None, repr=False, exclude=True)
    equipment_gateway_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    equipment_gateway_connect_timeout_seconds: float = Field(default=3.0, gt=0, le=30)
    equipment_heartbeat_timeout_seconds: int = Field(default=45, ge=10, le=3600)

    @property
    def is_staging(self) -> bool:
        return self.env == AppEnvironment.STAGING

    @property
    def is_deployment_environment(self) -> bool:
        return self.env in {AppEnvironment.STAGING, AppEnvironment.PRODUCTION}

    @property
    def trusted_proxy_ip_list(self) -> frozenset[str]:
        return frozenset(item.strip() for item in self.trusted_proxy_ips.split(",") if item.strip())

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("Secret key must contain at least 32 characters")
        return value

    @field_validator("payment_provider")
    @classmethod
    def normalize_payment_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("Payment provider must be configured")
        return normalized

    @field_validator("sms_provider", "sms_primary_provider")
    @classmethod
    def normalize_required_sms_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("SMS provider must be configured")
        return normalized

    @field_validator("sms_secondary_provider", "sms_tertiary_provider")
    @classmethod
    def normalize_optional_sms_provider(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip().lower() or None

    @field_validator("sms_message_template")
    @classmethod
    def validate_sms_message_template(cls, value: str) -> str:
        if value.count("{code}") != 1:
            raise ValueError("SMS message template must contain {code} exactly once")
        return value

    @field_validator("smsby_alphaname_id")
    @classmethod
    def normalize_smsby_alphaname_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            return None
        if not normalized.isdigit() or int(normalized) <= 0:
            raise ValueError("SMS.BY alpha-name ID must be a positive integer")
        return normalized

    @field_validator("auth_dev_code", "email_dev_code")
    @classmethod
    def validate_development_auth_code(cls, value: str | None) -> str | None:
        if value is not None and (len(value) != 6 or not value.isascii() or not value.isdigit()):
            raise ValueError("Development authentication codes must contain exactly six digits")
        return value

    @property
    def disabled_sms_provider_names(self) -> frozenset[str]:
        return frozenset(
            item.strip().lower() for item in self.sms_disabled_providers.split(",") if item.strip()
        )

    @model_validator(mode="after")
    def validate_payment_security_configuration(self) -> "Settings":
        if self.dev_auth_diagnostics and self.env in {
            AppEnvironment.STAGING,
            AppEnvironment.PRODUCTION,
        }:
            raise ValueError(
                "Development authentication diagnostics are forbidden in staging and production"
            )
        _ = self.top_up_amounts_minor
        is_fake = self.payment_provider == "fake"
        is_bepaid = self.payment_provider == "bepaid"

        if self.is_production:
            if is_fake or self.allow_fake_payment_provider:
                raise ValueError("FakePaymentProvider is forbidden in production")
            if self.payment_provider_mode != PaymentProviderMode.PRODUCTION:
                raise ValueError("Sandbox payment provider mode is forbidden in production")
            self._require_https_callback(self.payment_return_base_url, "return")
            self._require_https_callback(self.payment_webhook_base_url, "webhook")

        if not self.is_production and self.payment_provider_mode == PaymentProviderMode.PRODUCTION:
            raise ValueError("Production payment provider mode is forbidden outside production")

        if is_fake:
            if not self.allow_fake_payment_provider:
                raise ValueError("FakePaymentProvider must be explicitly enabled")
            if self.payment_provider_mode != PaymentProviderMode.SANDBOX:
                raise ValueError("FakePaymentProvider supports sandbox mode only")
            if (
                self.fake_payment_webhook_secret is None
                or not self.fake_payment_webhook_secret.get_secret_value()
            ):
                raise ValueError("Fake payment webhook secret must be configured")
        else:
            missing: list[str] = []
            if self.payment_return_base_url is None:
                missing.append("PAYMENT_RETURN_BASE_URL")
            if self.payment_webhook_base_url is None:
                missing.append("PAYMENT_WEBHOOK_BASE_URL")
            if is_bepaid:
                if self.is_production or self.payment_provider_mode != PaymentProviderMode.SANDBOX:
                    raise ValueError("bePaid adapter supports sandbox mode only")
                self._require_https_callback(self.payment_return_base_url, "return")
                self._require_https_callback(self.payment_webhook_base_url, "webhook")
                if not self.bepaid_sandbox_shop_id:
                    missing.append("BEPAID_SANDBOX_SHOP_ID")
                if (
                    self.bepaid_sandbox_secret_key is None
                    or not self.bepaid_sandbox_secret_key.get_secret_value()
                ):
                    missing.append("BEPAID_SANDBOX_SECRET_KEY")
                if not self.bepaid_sandbox_public_key:
                    missing.append("BEPAID_SANDBOX_PUBLIC_KEY")
            else:
                if (
                    self.payment_provider_api_key is None
                    or not self.payment_provider_api_key.get_secret_value()
                ):
                    missing.append("PAYMENT_PROVIDER_API_KEY")
                if (
                    self.payment_provider_webhook_secret is None
                    or not self.payment_provider_webhook_secret.get_secret_value()
                ):
                    missing.append("PAYMENT_PROVIDER_WEBHOOK_SECRET")
            if missing:
                raise ValueError("Missing mandatory payment configuration: " + ", ".join(missing))
        if self.equipment_provider == "gateway" and (
            self.equipment_gateway_auth_token is None
            or not self.equipment_gateway_auth_token.get_secret_value()
        ):
            raise ValueError("Gateway equipment provider requires gateway service authentication")
        return self

    @staticmethod
    def _require_https_callback(url: AnyHttpUrl | None, kind: str) -> None:
        if url is None or url.scheme != "https":
            raise ValueError(f"Production payment {kind} URL must use HTTPS")

    @property
    def app_env(self) -> AppEnvironment:
        """Canonical application environment name used by payment integrations."""
        return self.env

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [item.strip() for item in self.cors_origins.split(",") if item.strip()]
        if not origins:
            if self.env in {AppEnvironment.DEVELOPMENT, AppEnvironment.TEST}:
                origins = list(DEVELOPMENT_CORS_ORIGINS)
            else:
                raise ValueError("CORS origins must be configured outside development and test")

        if "*" in origins:
            raise ValueError("Wildcard CORS origins are forbidden")
        if self.env in {AppEnvironment.STAGING, AppEnvironment.PRODUCTION} and any(
            urlsplit(origin).scheme != "https" or _is_local_hostname(urlsplit(origin).hostname)
            for origin in origins
        ):
            raise ValueError("Staging and production CORS origins must be non-local HTTPS origins")
        return origins

    @property
    def top_up_amounts_minor(self) -> tuple[int, ...]:
        values = tuple(
            sorted(
                {
                    int(item.strip())
                    for item in self.wash_session_top_up_amounts_minor.split(",")
                    if item.strip()
                }
            )
        )
        if not values or any(value <= 0 or value > 1_000_000 for value in values):
            raise ValueError("Wash-session top-up amounts must be positive minor units")
        return values

    @property
    def is_production(self) -> bool:
        return self.env == AppEnvironment.PRODUCTION

    @property
    def is_test(self) -> bool:
        return self.env == AppEnvironment.TEST


_DEVELOPMENT_PLACEHOLDERS = frozenset(
    {
        "change-me",
        "replace-with-at-least-32-random-characters",
        "replace-with-random-development-secret",
        "development-secret",
        "development-only-fake-webhook-secret",
    }
)


def deployment_configuration_readiness(settings: Settings | None = None) -> tuple[bool, str]:
    """Validate deployment-only invariants without contacting optional providers."""
    config = settings or get_settings()
    if not config.is_deployment_environment:
        return True, "development/test configuration"

    secret = config.secret_key.get_secret_value().strip().lower()
    if secret in _DEVELOPMENT_PLACEHOLDERS or any(
        marker in secret for marker in ("change-me", "replace-with", "development-only")
    ):
        return False, "Application secret must be replaced outside development and test"

    database = urlsplit(config.database_url)
    if _is_local_hostname(database.hostname):
        return False, "Database URL must not use a local host outside development and test"
    database_name = database.path.strip("/").lower()
    if config.is_staging and any(marker in database_name for marker in ("prod", "production")):
        return False, "Staging database URL must not target a production database"
    if config.is_production and "staging" in database_name:
        return False, "Production database URL must not target a staging database"

    redis = urlsplit(config.redis_url)
    if _is_local_hostname(redis.hostname):
        return False, "Redis URL must not use a local host outside development and test"
    if config.env == AppEnvironment.PRODUCTION and redis.scheme != "rediss":
        return False, "Production Redis URL must use rediss"
    if redis.password is None:
        return False, "Redis URL must include authentication outside development and test"

    if config.account_public_base_url is None:
        return False, "Account public base URL must be configured outside development and test"
    if config.account_public_base_url.scheme != "https":
        return False, "Account public base URL must use HTTPS outside development and test"

    fake_components = {
        "SMS": config.sms_provider == "fake"
        and not (config.is_staging and config.staging_allow_fake_sms),
        "email": config.email_provider == "fake"
        and not (config.is_staging and config.staging_allow_fake_email),
        "payment": (
            config.payment_provider == "fake"
            and not (config.is_staging and config.staging_non_payment_acceptance)
        )
        or (config.payment_provider != "fake" and config.allow_fake_payment_provider),
        "equipment": config.equipment_provider == "fake"
        and not (config.is_staging and config.staging_allow_fake_equipment),
    }
    forbidden = [name for name, is_fake in fake_components.items() if is_fake]
    if forbidden:
        return False, "Fake providers are forbidden outside development and test: " + ", ".join(
            forbidden
        )
    return True, "deployment configuration ready"


def ensure_deployment_startup_ready(settings: Settings | None = None) -> None:
    ready, reason = deployment_configuration_readiness(settings)
    if not ready:
        raise RuntimeError(reason)


@lru_cache
def get_settings() -> Settings:
    return Settings()
