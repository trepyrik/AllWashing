import pytest
from fastapi import HTTPException

from app.core.config import Settings
from app.core.secrets import protect_payment_method_token, reveal_payment_method_token
from app.core.security import hash_password, verify_password
from app.modules.auth.service import normalize_email, normalize_phone, normalize_username
from app.modules.payment_methods.service import SAVED_CARD_UNAVAILABLE, capability


def test_passwords_use_argon2id_and_verify_securely() -> None:
    encoded = hash_password("correct horse battery staple")
    assert encoded.startswith("$argon2id$")
    assert "correct horse" not in encoded
    assert verify_password(encoded, "correct horse battery staple") is True
    assert verify_password(encoded, "wrong password") is False


@pytest.mark.parametrize("password", ["short", "x" * 129])
def test_password_policy_rejects_out_of_range(password: str) -> None:
    with pytest.raises(ValueError):
        hash_password(password)


def test_identity_normalization_is_predictable() -> None:
    assert normalize_phone("29 123-45-67") == "+375291234567"
    assert normalize_email("  Customer@EXAMPLE.COM ") == (
        "Customer@EXAMPLE.COM",
        "Customer@example.com",
    )
    assert normalize_username("Customer.Name") == ("Customer.Name", "customer.name")


@pytest.mark.parametrize("username", ["admin", "white space", ".hidden", "two.."])
def test_invalid_or_reserved_usernames_are_rejected(username: str) -> None:
    with pytest.raises(HTTPException):
        normalize_username(username)


def test_provider_token_is_encrypted_at_rest() -> None:
    settings = Settings(secret_key="a-secure-test-secret-key-with-32-chars")
    token = "provider-token-never-exposed"
    ciphertext = protect_payment_method_token(token, settings)
    assert token not in ciphertext
    assert reveal_payment_method_token(ciphertext, settings) == token


def test_saved_card_capability_fails_closed() -> None:
    settings = Settings(
        secret_key="a-secure-test-secret-key-with-32-chars",
        saved_cards_enabled=True,
        bepaid_card_on_file_enabled=True,
    )
    assert capability(settings)["status"] == SAVED_CARD_UNAVAILABLE
