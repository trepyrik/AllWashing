import pytest
from pydantic import ValidationError

from app.core.config import Settings, deployment_configuration_readiness

SECRET = "randomly-generated-deployment-secret-value-123456"  # gitleaks:allow


def ready_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "secret_key": SECRET,
        "env": "staging",
        "database_url": "postgresql+asyncpg://app:db-password@postgres.internal:5432/allwashing",
        "redis_url": "rediss://:redis-password@redis.internal:6380/0",
        "account_public_base_url": "https://app.example.test",
        "cors_origins": "https://app.example.test",
        "sms_provider": "smsby",
        "smsby_api_key": "smsby-api-key",  # gitleaks:allow
        "smsby_alphaname_id": "123",
        "email_provider": "smtp",
        "payment_provider": "bepaid",
        "payment_provider_mode": "sandbox",
        "allow_fake_payment_provider": False,
        "payment_return_base_url": "https://app.example.test/payments/return",
        "payment_webhook_base_url": "https://api.example.test/payments/webhook",
        "bepaid_sandbox_shop_id": "sandbox-shop",
        "bepaid_sandbox_secret_key": "bepaid-secret",  # gitleaks:allow
        "bepaid_sandbox_public_key": "bepaid-public",
        "equipment_provider": "gateway",
    }
    values.update(overrides)
    return Settings(**values)


def test_staging_configuration_is_ready_without_contacting_external_services() -> None:
    ready, reason = deployment_configuration_readiness(ready_settings())
    assert ready is True
    assert reason == "deployment configuration ready"


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("secret_key", "replace-with-at-least-32-random-characters", "Application secret"),
        (
            "database_url",
            "postgresql+asyncpg://app:password@localhost:5432/allwashing",
            "Database URL",
        ),
        ("redis_url", "redis://:password@localhost:6379/0", "Redis URL"),
        ("account_public_base_url", "http://app.example.test", "HTTPS"),
        ("sms_provider", "fake", "Fake providers"),
        ("email_provider", "fake", "Fake providers"),
        ("equipment_provider", "fake", "Fake providers"),
    ],
)
def test_staging_configuration_fails_closed(field: str, value: str, message: str) -> None:
    settings = ready_settings(**{field: value})
    ready, reason = deployment_configuration_readiness(settings)
    assert ready is False
    assert message in reason


def test_production_requires_tls_authenticated_redis() -> None:
    settings = ready_settings(
        env="production",
        redis_url="redis://:password@redis.internal:6379/0",
        payment_provider="external",
        payment_provider_mode="production",
        payment_provider_api_key="provider-key",  # gitleaks:allow
        payment_provider_webhook_secret="webhook-secret",  # gitleaks:allow
    )
    ready, reason = deployment_configuration_readiness(settings)
    assert ready is False
    assert "rediss" in reason


def test_staging_rejects_production_database_name() -> None:
    settings = ready_settings(
        database_url="postgresql+asyncpg://app:db-password@postgres.internal:5432/allwashing_production"
    )
    ready, reason = deployment_configuration_readiness(settings)
    assert ready is False
    assert "production database" in reason


def test_production_rejects_staging_database_name() -> None:
    settings = ready_settings(
        env="production",
        database_url="postgresql+asyncpg://app:db-password@postgres.internal:5432/allwashing_staging",
        payment_provider="external",
        payment_provider_mode="production",
        payment_provider_api_key="provider-key",  # gitleaks:allow
        payment_provider_webhook_secret="webhook-secret",  # gitleaks:allow
    )
    ready, reason = deployment_configuration_readiness(settings)
    assert ready is False
    assert "staging database" in reason


def test_staging_rejects_fake_payment_configuration() -> None:
    settings = ready_settings(
        env="staging",
        payment_provider="fake",
        payment_provider_mode="sandbox",
        allow_fake_payment_provider=True,
        fake_payment_webhook_secret="staging-fake-secret",  # gitleaks:allow
    )
    ready, reason = deployment_configuration_readiness(settings)
    assert ready is False
    assert "Fake providers" in reason


def test_staging_explicit_non_payment_policy_allows_controlled_fakes() -> None:
    settings = ready_settings(
        sms_provider="fake",
        email_provider="fake",
        payment_provider="fake",
        allow_fake_payment_provider=True,
        fake_payment_webhook_secret="staging-fake-secret",  # gitleaks:allow
        staging_allow_fake_sms=True,
        staging_allow_fake_email=True,
        staging_non_payment_acceptance=True,
    )
    ready, reason = deployment_configuration_readiness(settings)
    assert ready is True
    assert reason == "deployment configuration ready"


def test_local_defaults_remain_usable() -> None:
    settings = Settings(
        secret_key="local-development-secret-that-is-at-least-32-characters",
        fake_payment_webhook_secret="local-fake-webhook-secret",
    )
    assert deployment_configuration_readiness(settings) == (
        True,
        "development/test configuration",
    )


def test_invalid_secret_is_still_rejected_at_model_boundary() -> None:
    with pytest.raises(ValidationError):
        Settings(secret_key="too-short")
