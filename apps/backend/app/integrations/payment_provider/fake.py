import hashlib
import hmac
import json
from typing import Any

from app.core.config import get_settings
from app.core.errors import DomainError
from app.integrations.payment_provider.base import (
    ProviderCheckout,
    ProviderResult,
    VerifiedWebhook,
)


class FakePaymentProvider:
    name = "fake"

    def __init__(self, *, capture_succeeds: bool = True) -> None:
        self.capture_succeeds = capture_succeeds

    async def create_authorization(
        self, *, payment_id: str, amount_minor: int, currency: str
    ) -> ProviderCheckout:
        provider_id = f"fake_{payment_id}"
        return ProviderCheckout(
            provider_payment_id=provider_id,
            checkout_url=f"/api/v1/dev/fake-payments/{payment_id}/authorize",
        )

    async def capture(self, *, provider_payment_id: str, amount_minor: int) -> ProviderResult:
        if self.capture_succeeds:
            return ProviderResult(success=True)
        return ProviderResult(success=False, code="capture_failed", message="Fake capture failed")

    async def void_authorization(self, *, provider_payment_id: str) -> ProviderResult:
        return ProviderResult(success=True)

    async def refund(self, *, provider_payment_id: str, amount_minor: int) -> ProviderResult:
        return ProviderResult(success=True)

    async def get_status(self, *, provider_payment_id: str) -> str:
        return "AUTHORIZED"

    def parse_and_verify_webhook(self, raw_body: bytes, signature: str) -> VerifiedWebhook:
        expected = hmac.new(
            get_settings().fake_payment_webhook_secret.encode(), raw_body, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise DomainError(
                "invalid_webhook_signature", "Invalid webhook signature", status_code=401
            )
        try:
            payload: dict[str, Any] = json.loads(raw_body)
            return VerifiedWebhook(
                provider_event_id=str(payload["event_id"]),
                provider_payment_id=str(payload["provider_payment_id"]),
                event_type=str(payload["event_type"]),
                amount_minor=int(payload["amount_minor"]),
                currency=str(payload["currency"]),
                provider_account_id=payload.get("provider_account_id"),
                payload=payload,
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise DomainError(
                "invalid_webhook", "Malformed webhook payload", status_code=422
            ) from exc


def sign_fake_webhook(payload: dict[str, Any]) -> tuple[bytes, str]:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    signature = hmac.new(
        get_settings().fake_payment_webhook_secret.encode(), body, hashlib.sha256
    ).hexdigest()
    return body, signature
