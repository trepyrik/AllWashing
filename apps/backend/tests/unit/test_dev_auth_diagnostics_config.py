import pytest

from app.core.config import Settings

SECRET_KEY = "development-diagnostics-test-secret-key"


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_auth_diagnostics_configuration_is_rejected_outside_development(
    environment: str,
) -> None:
    with pytest.raises(ValueError, match="diagnostics are forbidden"):
        Settings(
            secret_key=SECRET_KEY,
            env=environment,
            dev_auth_diagnostics=True,
            fake_payment_webhook_secret="test-only-fake-payment-webhook-secret",
        )


@pytest.mark.parametrize("field", ["auth_dev_code", "email_dev_code"])
@pytest.mark.parametrize("invalid_code", ["12345", "1234567", "abcdef", "１２３４５６"])
def test_development_auth_codes_must_be_six_ascii_digits(
    field: str,
    invalid_code: str,
) -> None:
    with pytest.raises(ValueError, match="exactly six digits"):
        Settings(
            secret_key=SECRET_KEY,
            fake_payment_webhook_secret="test-only-fake-payment-webhook-secret",
            **{field: invalid_code},
        )
