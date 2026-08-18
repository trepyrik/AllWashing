from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.core.config import Settings, get_settings
from app.modules.payment_accounts.errors import PaymentCredentialUnavailable


class PaymentProviderCredentials(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    webhook_secret: SecretStr | None = Field(default=None, exclude=True, repr=False)


class BePaidCredentials(PaymentProviderCredentials):
    shop_id: str = Field(exclude=True, repr=False)
    secret_key: SecretStr = Field(exclude=True, repr=False)
    webhook_public_key: str = Field(exclude=True, repr=False)


class PaymentCredentialResolver(Protocol):
    async def resolve(self, credential_reference: str) -> PaymentProviderCredentials: ...


class InMemoryPaymentCredentialResolver:
    def __init__(self, values: dict[str, PaymentProviderCredentials] | None = None) -> None:
        self._values = dict(values or {})

    def __repr__(self) -> str:
        return f"InMemoryPaymentCredentialResolver(references={len(self._values)})"

    async def resolve(self, credential_reference: str) -> PaymentProviderCredentials:
        credentials = self._values.get(credential_reference)
        if credentials is None:
            raise PaymentCredentialUnavailable()
        return credentials


_development_values = {
    "fake/demo": PaymentProviderCredentials(
        api_key=SecretStr("fake-development-only-api-key"),
        webhook_secret=SecretStr("fake-development-only-webhook-secret"),
    ),
    "fake/test": PaymentProviderCredentials(
        api_key=SecretStr("fake-test-only-api-key"),
        webhook_secret=SecretStr("fake-test-only-webhook-secret"),
    ),
}


def get_payment_credential_resolver(
    settings: Settings | None = None,
) -> PaymentCredentialResolver:
    config = settings or get_settings()
    values = dict(_development_values)
    if (
        config.bepaid_sandbox_shop_id
        and config.bepaid_sandbox_secret_key is not None
        and config.bepaid_sandbox_secret_key.get_secret_value()
        and config.bepaid_sandbox_public_key
    ):
        values[config.bepaid_sandbox_credential_reference] = BePaidCredentials(
            shop_id=config.bepaid_sandbox_shop_id,
            secret_key=config.bepaid_sandbox_secret_key,
            webhook_public_key=config.bepaid_sandbox_public_key,
        )
    return InMemoryPaymentCredentialResolver(values)
