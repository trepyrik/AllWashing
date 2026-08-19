import hashlib
import hmac
import json
from datetime import datetime
from typing import Any

from app.core.errors import DomainError
from app.core.secrets import fake_payment_webhook_secret
from app.integrations.payment_provider.base import (
    AuthorizationResult,
    CaptureResult,
    ProviderOperationOutcome,
    ProviderOperationTransaction,
    ProviderPaymentState,
    ProviderPaymentStatus,
    RefundResult,
    VerifiedWebhookEvent,
    VoidResult,
)


class FakePaymentProvider:
    name = "fake"

    def __init__(self, *, capture_succeeds: bool = True) -> None:
        self.capture_succeeds = capture_succeeds

    async def create_authorization(
        self,
        *,
        payment_id: str,
        amount_minor: int,
        currency: str,
        request_id: str,
        expires_at: datetime,
    ) -> AuthorizationResult:
        provider_id = f"fake_{payment_id}"
        return AuthorizationResult(
            provider_payment_id=provider_id,
            checkout_url=f"/api/v1/dev/fake-payments/{payment_id}/authorize",
            provider_request_id=f"fake-request-{request_id}",
        )

    async def capture(
        self,
        *,
        provider_transaction_id: str,
        amount_minor: int,
        currency: str,
        tracking_id: str,
        request_id: str,
    ) -> CaptureResult:
        if self.capture_succeeds:
            return CaptureResult(
                outcome=ProviderOperationOutcome.SUCCEEDED,
                captured_amount_minor=amount_minor,
                provider_request_id=f"fake-request-{request_id}",
                provider_operation_id=f"fake-capture-{provider_transaction_id}",
                provider_status="successful",
            )
        return CaptureResult(
            outcome=ProviderOperationOutcome.REJECTED,
            code="capture_failed",
            message="Fake capture failed",
            provider_request_id=f"fake-request-{request_id}",
            provider_status="failed",
        )

    async def void_authorization(
        self,
        *,
        provider_transaction_id: str,
        amount_minor: int,
        currency: str,
        tracking_id: str,
        request_id: str,
    ) -> VoidResult:
        return VoidResult(
            outcome=ProviderOperationOutcome.SUCCEEDED,
            provider_request_id=f"fake-request-{request_id}",
            provider_operation_id=f"fake-void-{provider_transaction_id}",
            provider_status="successful",
            voided_amount_minor=amount_minor,
        )

    async def refund(
        self,
        *,
        parent_provider_transaction_id: str,
        amount_minor: int,
        currency: str,
        tracking_id: str,
        request_id: str,
        reason: str,
    ) -> RefundResult:
        return RefundResult(
            outcome=ProviderOperationOutcome.SUCCEEDED,
            provider_request_id=f"fake-request-{request_id}",
            provider_operation_id=f"fake-refund-{parent_provider_transaction_id}",
            provider_status="successful",
            refunded_amount_minor=amount_minor,
        )

    async def get_payment_status(
        self,
        *,
        provider_payment_id: str,
        request_id: str,
        expectation: object | None = None,
        provider_transaction_id: str | None = None,
    ) -> ProviderPaymentStatus:
        return ProviderPaymentStatus(
            status=ProviderPaymentState.AUTHORIZED,
            provider_payment_id=provider_payment_id,
            provider_request_id=f"fake-request-{request_id}",
        )

    async def query_operation_by_uid(
        self, *, provider_operation_id: str, request_id: str
    ) -> ProviderOperationTransaction | None:
        return None

    async def query_operations_by_tracking_id(
        self, *, tracking_id: str, request_id: str
    ) -> tuple[ProviderOperationTransaction, ...]:
        return ()

    def verify_and_parse_webhook(self, raw_body: bytes, signature: str) -> VerifiedWebhookEvent:
        expected = hmac.new(
            fake_payment_webhook_secret().encode(), raw_body, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise DomainError(
                "invalid_webhook_signature", "Invalid webhook signature", status_code=401
            )
        try:
            payload: dict[str, Any] = json.loads(raw_body)
            return VerifiedWebhookEvent(
                provider_event_id=str(payload["event_id"]),
                provider_payment_id=str(payload["provider_payment_id"]),
                event_type=str(payload["event_type"]),
                amount_minor=int(payload["amount_minor"]),
                currency=str(payload["currency"]),
                provider_account_id=payload.get("provider_account_id"),
                provider_transaction_id=str(
                    payload.get("provider_transaction_id")
                    or f"fake-auth-{payload['provider_payment_id']}"
                ),
                payload=payload,
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise DomainError(
                "invalid_webhook", "Malformed webhook payload", status_code=422
            ) from exc


def sign_fake_webhook(payload: dict[str, Any]) -> tuple[bytes, str]:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    signature = hmac.new(fake_payment_webhook_secret().encode(), body, hashlib.sha256).hexdigest()
    return body, signature
