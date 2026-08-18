from pydantic import SecretStr

from app.core.config import Settings, get_settings


def _reveal(value: SecretStr | None, *, name: str) -> str:
    if value is None:
        raise RuntimeError(f"{name} is not configured")
    secret = value.get_secret_value()
    if not secret:
        raise RuntimeError(f"{name} is not configured")
    return secret


def application_secret(settings: Settings | None = None) -> str:
    return _reveal((settings or get_settings()).secret_key, name="application secret")


def payment_provider_api_key(settings: Settings | None = None) -> str:
    return _reveal(
        (settings or get_settings()).payment_provider_api_key,
        name="payment provider API key",
    )


def payment_provider_webhook_secret(settings: Settings | None = None) -> str:
    return _reveal(
        (settings or get_settings()).payment_provider_webhook_secret,
        name="payment provider webhook secret",
    )


def fake_payment_webhook_secret(settings: Settings | None = None) -> str:
    return _reveal(
        (settings or get_settings()).fake_payment_webhook_secret,
        name="fake payment webhook secret",
    )
