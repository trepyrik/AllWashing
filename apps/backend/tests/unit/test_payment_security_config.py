import pytest
from pydantic import ValidationError

from app.core.config import Settings

SECRET_KEY = "application-secret-that-is-at-least-32-characters"  # gitleaks:allow
API_KEY = "provider-api-key-must-not-be-serialized"
WEBHOOK_SECRET = "provider-webhook-secret-must-not-be-serialized"
BEPAID_SECRET = "bepaid-secret-must-not-be-serialized"


def real_provider_settings(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "secret_key": SECRET_KEY,
        "payment_provider": "future-acquirer",
        "allow_fake_payment_provider": False,
        "payment_provider_mode": "production",
        "payment_return_base_url": "https://app.example.test/payments/return",
        "payment_webhook_base_url": "https://api.example.test/payments/webhook",
        "payment_provider_api_key": API_KEY,
        "payment_provider_webhook_secret": WEBHOOK_SECRET,
    }
    values.update(overrides)
    return values


def test_fake_payment_provider_is_rejected_in_production() -> None:
    with pytest.raises(ValidationError, match="FakePaymentProvider is forbidden"):
        Settings(
            secret_key=SECRET_KEY,
            env="production",
            payment_provider="fake",
            allow_fake_payment_provider=True,
        )


def test_sandbox_mode_is_rejected_in_production() -> None:
    with pytest.raises(ValidationError, match="Sandbox payment provider mode is forbidden"):
        Settings(**real_provider_settings(env="production", payment_provider_mode="sandbox"))


@pytest.mark.parametrize("environment", ["development", "test", "staging"])
def test_production_mode_is_rejected_outside_production(environment: str) -> None:
    with pytest.raises(ValidationError, match="Production payment provider mode is forbidden"):
        Settings(**real_provider_settings(env=environment))


@pytest.mark.parametrize(
    ("field", "message"),
    [
        ("payment_return_base_url", "return URL must use HTTPS"),
        ("payment_webhook_base_url", "webhook URL must use HTTPS"),
    ],
)
def test_production_callback_urls_require_https(field: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Settings(**real_provider_settings(env="production", **{field: "http://example.test"}))


def test_missing_mandatory_provider_configuration_fails_fast() -> None:
    with pytest.raises(ValidationError, match="Missing mandatory payment configuration"):
        Settings(
            secret_key=SECRET_KEY,
            payment_provider="future-acquirer",
            allow_fake_payment_provider=False,
        )


def test_missing_fake_webhook_secret_fails_fast() -> None:
    with pytest.raises(ValidationError, match="Fake payment webhook secret"):
        Settings(secret_key=SECRET_KEY, fake_payment_webhook_secret=None)


def test_secret_values_are_absent_from_serialization_and_repr() -> None:
    settings = Settings(
        **real_provider_settings(
            env="development",
            payment_provider_mode="sandbox",
            fake_payment_webhook_secret="fake-secret-must-not-be-serialized",
        )
    )

    dumped = settings.model_dump()
    serialized = settings.model_dump_json()
    representation = repr(settings)

    assert "secret_key" not in dumped
    assert "payment_provider_api_key" not in dumped
    assert "payment_provider_webhook_secret" not in dumped
    assert "fake_payment_webhook_secret" not in dumped
    for secret in (SECRET_KEY, API_KEY, WEBHOOK_SECRET, "fake-secret-must-not-be-serialized"):
        assert secret not in serialized
        assert secret not in representation


def bepaid_settings(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "secret_key": SECRET_KEY,
        "env": "test",
        "payment_provider": "bepaid",
        "payment_provider_mode": "sandbox",
        "allow_fake_payment_provider": False,
        "payment_return_base_url": "https://app.example.test/payments/return",
        "payment_webhook_base_url": "https://api.example.test/payments/webhooks",
        "bepaid_sandbox_shop_id": "sandbox-shop",
        "bepaid_sandbox_secret_key": BEPAID_SECRET,
        "bepaid_sandbox_public_key": "test-only-public-key",
    }
    values.update(overrides)
    return values


def test_bepaid_requires_sandbox_credentials_and_https_callbacks() -> None:
    with pytest.raises(ValidationError, match="BEPAID_SANDBOX_SHOP_ID"):
        Settings(**bepaid_settings(bepaid_sandbox_shop_id=None))
    with pytest.raises(ValidationError, match="BEPAID_SANDBOX_SECRET_KEY"):
        Settings(**bepaid_settings(bepaid_sandbox_secret_key=None))
    with pytest.raises(ValidationError, match="BEPAID_SANDBOX_PUBLIC_KEY"):
        Settings(**bepaid_settings(bepaid_sandbox_public_key=None))
    with pytest.raises(ValidationError, match="return URL must use HTTPS"):
        Settings(**bepaid_settings(payment_return_base_url="http://app.example.test/return"))


@pytest.mark.parametrize(
    ("environment", "mode"),
    [("production", "sandbox"), ("production", "production"), ("test", "production")],
)
def test_bepaid_production_combinations_fail_closed(environment: str, mode: str) -> None:
    with pytest.raises(ValidationError):
        Settings(**bepaid_settings(env=environment, payment_provider_mode=mode))


def test_bepaid_settings_do_not_serialize_credentials() -> None:
    settings = Settings(**bepaid_settings())

    assert "bepaid_sandbox_shop_id" not in settings.model_dump()
    assert "bepaid_sandbox_secret_key" not in settings.model_dump()
    assert "bepaid_sandbox_public_key" not in settings.model_dump()
    assert BEPAID_SECRET not in settings.model_dump_json()
    assert BEPAID_SECRET not in repr(settings)
