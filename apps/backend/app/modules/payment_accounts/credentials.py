from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.modules.payment_accounts.errors import PaymentCredentialUnavailable


class PaymentProviderCredentials(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    api_key: SecretStr = Field(exclude=True, repr=False)
    webhook_secret: SecretStr | None = Field(default=None, exclude=True, repr=False)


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


_development_resolver = InMemoryPaymentCredentialResolver(
    {
        "fake/demo": PaymentProviderCredentials(
            api_key=SecretStr("fake-development-only-api-key"),
            webhook_secret=SecretStr("fake-development-only-webhook-secret"),
        ),
        "fake/test": PaymentProviderCredentials(
            api_key=SecretStr("fake-test-only-api-key"),
            webhook_secret=SecretStr("fake-test-only-webhook-secret"),
        ),
    }
)


def get_payment_credential_resolver() -> PaymentCredentialResolver:
    return _development_resolver
