from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol


@dataclass(frozen=True)
class AuthorizationResult:
    provider_payment_id: str
    checkout_url: str | None
    provider_request_id: str | None = None
    provider_account_id: str | None = None
    customer_action_required: bool = False


class ProviderOperationOutcome(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    REJECTED = "REJECTED"
    UNKNOWN = "UNKNOWN"


class ProviderOperationState(StrEnum):
    SUCCESSFUL = "SUCCESSFUL"
    FAILED = "FAILED"
    INCOMPLETE = "INCOMPLETE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class ProviderOperationTransaction:
    """Sanitized provider facts used to reconcile a financial operation."""

    provider_operation_id: str
    operation_type: str
    status: ProviderOperationState
    tracking_id: str
    parent_uid: str
    amount_minor: int
    currency: str
    test: bool
    merchant_id: str | None = None


@dataclass(frozen=True)
class CaptureResult:
    outcome: ProviderOperationOutcome
    retryable: bool = False
    code: str | None = None
    message: str | None = None
    provider_request_id: str | None = None
    provider_operation_id: str | None = None
    provider_status: str | None = None
    captured_amount_minor: int | None = None

    @property
    def success(self) -> bool:
        return self.outcome == ProviderOperationOutcome.SUCCEEDED


@dataclass(frozen=True)
class VoidResult:
    outcome: ProviderOperationOutcome
    retryable: bool = False
    code: str | None = None
    message: str | None = None
    provider_request_id: str | None = None
    provider_operation_id: str | None = None
    provider_status: str | None = None
    voided_amount_minor: int | None = None

    @property
    def success(self) -> bool:
        return self.outcome == ProviderOperationOutcome.SUCCEEDED


@dataclass(frozen=True)
class RefundResult:
    outcome: ProviderOperationOutcome
    retryable: bool = False
    code: str | None = None
    message: str | None = None
    provider_request_id: str | None = None
    provider_operation_id: str | None = None
    provider_status: str | None = None
    refunded_amount_minor: int | None = None

    @property
    def success(self) -> bool:
        return self.outcome == ProviderOperationOutcome.SUCCEEDED


class ProviderPaymentState(StrEnum):
    PENDING = "PENDING"
    CUSTOMER_ACTION_REQUIRED = "CUSTOMER_ACTION_REQUIRED"
    AUTHORIZED = "AUTHORIZED"
    CAPTURED = "CAPTURED"
    VOIDED = "VOIDED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class ProviderPaymentStatus:
    status: ProviderPaymentState
    provider_payment_id: str
    amount_minor: int | None = None
    currency: str | None = None
    provider_request_id: str | None = None
    provider_transaction_id: str | None = None


@dataclass(frozen=True)
class PaymentStatusExpectation:
    payment_id: str
    amount_minor: int
    currency: str


@dataclass(frozen=True)
class VerifiedWebhookEvent:
    provider_event_id: str
    provider_payment_id: str
    event_type: str
    amount_minor: int
    currency: str
    provider_account_id: str | None
    payload: dict[str, Any]
    provider_transaction_id: str | None = None
    tracking_id: str | None = None
    provider_status: str | None = None
    test: bool | None = None


class PaymentProvider(Protocol):
    name: str

    async def create_authorization(
        self,
        *,
        payment_id: str,
        amount_minor: int,
        currency: str,
        request_id: str,
        expires_at: datetime,
    ) -> AuthorizationResult: ...

    async def capture(
        self,
        *,
        provider_transaction_id: str,
        amount_minor: int,
        currency: str,
        tracking_id: str,
        request_id: str,
    ) -> CaptureResult: ...

    async def void_authorization(
        self,
        *,
        provider_transaction_id: str,
        amount_minor: int,
        currency: str,
        tracking_id: str,
        request_id: str,
    ) -> VoidResult: ...

    async def refund(
        self,
        *,
        parent_provider_transaction_id: str,
        amount_minor: int,
        currency: str,
        tracking_id: str,
        request_id: str,
        reason: str,
    ) -> RefundResult: ...

    async def get_payment_status(
        self,
        *,
        provider_payment_id: str,
        request_id: str,
        expectation: PaymentStatusExpectation | None = None,
        provider_transaction_id: str | None = None,
    ) -> ProviderPaymentStatus: ...

    async def query_operation_by_uid(
        self, *, provider_operation_id: str, request_id: str
    ) -> ProviderOperationTransaction | None: ...

    async def query_operations_by_tracking_id(
        self, *, tracking_id: str, request_id: str
    ) -> tuple[ProviderOperationTransaction, ...]: ...

    def verify_and_parse_webhook(self, raw_body: bytes, signature: str) -> VerifiedWebhookEvent: ...
