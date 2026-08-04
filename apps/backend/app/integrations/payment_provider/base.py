from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ProviderCheckout:
    provider_payment_id: str
    checkout_url: str | None


@dataclass(frozen=True)
class ProviderResult:
    success: bool
    retryable: bool = False
    code: str | None = None
    message: str | None = None


@dataclass(frozen=True)
class VerifiedWebhook:
    provider_event_id: str
    provider_payment_id: str
    event_type: str
    amount_minor: int
    currency: str
    provider_account_id: str | None
    payload: dict[str, Any]


class PaymentProvider(Protocol):
    name: str

    async def create_authorization(
        self, *, payment_id: str, amount_minor: int, currency: str
    ) -> ProviderCheckout: ...

    async def capture(self, *, provider_payment_id: str, amount_minor: int) -> ProviderResult: ...

    async def void_authorization(self, *, provider_payment_id: str) -> ProviderResult: ...

    async def refund(self, *, provider_payment_id: str, amount_minor: int) -> ProviderResult: ...

    async def get_status(self, *, provider_payment_id: str) -> str: ...

    def parse_and_verify_webhook(self, raw_body: bytes, signature: str) -> VerifiedWebhook: ...
