import base64
import hashlib

from cryptography.fernet import Fernet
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


def _payment_method_fernet(settings: Settings | None = None) -> Fernet:
    secret = application_secret(settings)
    key = base64.urlsafe_b64encode(
        hashlib.sha256(f"allwashing:saved-payment-method:{secret}".encode()).digest()
    )
    return Fernet(key)


def protect_payment_method_token(token: str, settings: Settings | None = None) -> str:
    if not token:
        raise ValueError("Provider token must not be empty")
    return _payment_method_fernet(settings).encrypt(token.encode()).decode()


def reveal_payment_method_token(ciphertext: str, settings: Settings | None = None) -> str:
    return _payment_method_fernet(settings).decrypt(ciphertext.encode()).decode()
