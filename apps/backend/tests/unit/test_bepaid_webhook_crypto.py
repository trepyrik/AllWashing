import base64
import json
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.core.config import Settings
from app.core.errors import DomainError
from app.integrations.payment_provider.bepaid import BePaidPaymentProvider
from app.integrations.payment_provider.errors import (
    ProviderAuthenticationError,
    ProviderProtocolError,
)
from app.modules.payment_accounts.credentials import BePaidCredentials
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payments.bepaid_webhook_service import (
    validate_webhook_body_size,
    validate_webhook_envelope,
)

SHOP_ID = "sandbox-webhook-shop"
SECRET = "test-webhook-secret"


@pytest.fixture(scope="module")
def key_pair() -> tuple[rsa.RSAPrivateKey, str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return private_key, public_key.decode("ascii")


def provider(public_key: str) -> BePaidPaymentProvider:
    settings = Settings(
        secret_key="test-secret-key-that-is-at-least-32-characters",
        env="test",
        fake_payment_webhook_secret="test-only-fake-webhook-secret",
    )
    account = PaymentProviderAccount(
        id=uuid4(),
        company_id=uuid4(),
        provider="bepaid",
        provider_mode=PaymentProviderAccountMode.SANDBOX,
        external_merchant_id=SHOP_ID,
        credential_reference="bepaid/sandbox/webhook-test",
        status=PaymentProviderAccountStatus.ACTIVE,
        is_default=True,
    )
    credentials = BePaidCredentials(
        shop_id=SHOP_ID,
        secret_key=SECRET,
        webhook_public_key=public_key,
    )
    return BePaidPaymentProvider(account=account, credentials=credentials, settings=settings)


def body(**overrides: object) -> bytes:
    transaction: dict[str, object] = {
        "uid": "9d289bbd-4ec7-466a-9cc5-b585ea565e15",
        "type": "authorization",
        "status": "successful",
        "tracking_id": "8b17e785-2131-46b6-900a-bfb80a6435e0",
        "amount": 1000,
        "currency": "BYN",
        "test": True,
    }
    transaction.update(overrides)
    return json.dumps({"transaction": transaction}, separators=(",", ":")).encode()


def sign(private_key: rsa.RSAPrivateKey, raw_body: bytes) -> str:
    signature = private_key.sign(raw_body, padding.PKCS1v15(), hashes.SHA256())
    return base64.b64encode(signature).decode("ascii")


def test_valid_raw_body_signature_is_accepted(
    key_pair: tuple[rsa.RSAPrivateKey, str],
) -> None:
    private_key, public_key = key_pair
    raw_body = body()

    verified = provider(public_key).verify_and_parse_webhook(raw_body, sign(private_key, raw_body))

    assert verified.event_type == "authorization.succeeded"
    assert verified.amount_minor == 1000
    assert verified.currency == "BYN"
    assert verified.test is True


@pytest.mark.parametrize("mutation", [b" ", b"\n"])
def test_changed_raw_byte_or_whitespace_rejects_original_signature(
    key_pair: tuple[rsa.RSAPrivateKey, str], mutation: bytes
) -> None:
    private_key, public_key = key_pair
    raw_body = body()

    with pytest.raises(ProviderAuthenticationError):
        provider(public_key).verify_and_parse_webhook(
            raw_body + mutation, sign(private_key, raw_body)
        )


@pytest.mark.parametrize("signature", ["%%%", "", "dHJ1bmNhdGVk"])
def test_invalid_base64_missing_or_truncated_signature_is_rejected(
    key_pair: tuple[rsa.RSAPrivateKey, str], signature: str
) -> None:
    _, public_key = key_pair
    with pytest.raises(ProviderAuthenticationError):
        provider(public_key).verify_and_parse_webhook(body(), signature)


def test_wrong_public_key_is_rejected(key_pair: tuple[rsa.RSAPrivateKey, str]) -> None:
    private_key, _ = key_pair
    wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    wrong_public = wrong_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    raw_body = body()
    with pytest.raises(ProviderAuthenticationError):
        provider(wrong_public.decode()).verify_and_parse_webhook(
            raw_body, sign(private_key, raw_body)
        )


def test_unloadable_public_key_is_rejected(key_pair: tuple[rsa.RSAPrivateKey, str]) -> None:
    private_key, _ = key_pair
    raw_body = body()
    with pytest.raises(ProviderAuthenticationError):
        provider("not-a-public-key").verify_and_parse_webhook(raw_body, sign(private_key, raw_body))


@pytest.mark.parametrize("raw_body", [b"not-json", b"[]"])
def test_signed_malformed_or_unexpected_json_is_rejected_after_verification(
    key_pair: tuple[rsa.RSAPrivateKey, str], raw_body: bytes
) -> None:
    private_key, public_key = key_pair
    with pytest.raises(ProviderProtocolError):
        provider(public_key).verify_and_parse_webhook(raw_body, sign(private_key, raw_body))


def test_webhook_envelope_rejects_content_type_and_oversized_body() -> None:
    validate_webhook_envelope(
        content_type="application/json; charset=UTF-8",
        content_length="100",
        max_body_bytes=1024,
    )
    with pytest.raises(DomainError) as content_type_error:
        validate_webhook_envelope(
            content_type="text/plain", content_length="100", max_body_bytes=1024
        )
    assert content_type_error.value.status_code == 415
    with pytest.raises(DomainError) as declared_size_error:
        validate_webhook_envelope(
            content_type="application/json", content_length="1025", max_body_bytes=1024
        )
    assert declared_size_error.value.status_code == 413
    with pytest.raises(DomainError) as actual_size_error:
        validate_webhook_body_size(b"x" * 1025, 1024)
    assert actual_size_error.value.status_code == 413
