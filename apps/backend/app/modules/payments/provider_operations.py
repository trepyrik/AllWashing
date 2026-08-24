from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4, uuid5

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import ConflictError, DomainError
from app.integrations.payment_provider.base import (
    CaptureResult,
    PaymentProvider,
    ProviderOperationOutcome,
    RefundResult,
    VoidResult,
)
from app.integrations.payment_provider.errors import ProviderError
from app.integrations.payment_provider.factory import get_payment_provider_for_account
from app.integrations.payment_provider.http import PaymentHttpClient
from app.modules.audit.service import add_audit
from app.modules.payment_accounts.credentials import PaymentCredentialResolver
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payments.models import (
    PaymentProviderOperation,
    PaymentProviderOperationStatus,
    PaymentProviderOperationType,
    PaymentReconciliationStatus,
    PaymentStatus,
    PaymentTransaction,
    Refund,
    RefundReasonCode,
    RefundStatus,
)
from app.modules.payments.state_machine import PaymentStateMachine

logger = structlog.get_logger()

_OPERATION_REQUEST_NAMESPACE = UUID("673d19dd-6942-4dfa-a3da-ec31f15c4f1e")
type ProviderResult = CaptureResult | VoidResult | RefundResult
type AfterProviderCall = Callable[[], Awaitable[None]]


@dataclass(frozen=True)
class SettlementClaim:
    operation_id: UUID
    claim_token: str
    payment_id: UUID
    provider_account_id: UUID
    operation_type: PaymentProviderOperationType
    parent_provider_transaction_id: str
    amount_minor: int
    currency: str
    tracking_id: str
    request_id: str
    refund_id: UUID | None = None
    refund_reason: str | None = None


def provider_operation_request_id(
    payment_id: UUID,
    operation_type: PaymentProviderOperationType,
    *,
    refund_id: UUID | None = None,
) -> str:
    """Return the stable RequestID for one logical provider operation."""
    if operation_type == PaymentProviderOperationType.REFUND:
        if refund_id is None:
            raise ValueError("Refund operation identity is required")
        identity = refund_id
    else:
        identity = payment_id
    return str(uuid5(_OPERATION_REQUEST_NAMESPACE, f"{identity}:{operation_type.value}:v1"))


REFUND_PROVIDER_REASONS: dict[RefundReasonCode, str] = {
    RefundReasonCode.CUSTOMER_REQUEST: "Customer request",
    RefundReasonCode.SERVICE_NOT_DELIVERED: "Service not delivered",
    RefundReasonCode.SERVICE_QUALITY: "Service quality issue",
    RefundReasonCode.DUPLICATE_CHARGE: "Duplicate charge",
    RefundReasonCode.OPERATOR_CORRECTION: "Operator correction",
    RefundReasonCode.OTHER: "Administrative refund",
}


def refund_provider_reason(reason_code: RefundReasonCode) -> str:
    return REFUND_PROVIDER_REASONS[reason_code]


async def enqueue_provider_operation(
    db: AsyncSession,
    *,
    payment: PaymentTransaction,
    operation_type: PaymentProviderOperationType,
) -> PaymentProviderOperation:
    """Persist an immutable settlement intent in the caller's active transaction."""
    if not db.in_transaction():
        raise RuntimeError("Settlement enqueue requires an active database transaction")
    operation = await db.scalar(
        select(PaymentProviderOperation)
        .where(PaymentProviderOperation.payment_id == payment.id)
        .with_for_update()
    )
    if operation is not None:
        if operation.operation_type != operation_type:
            raise ConflictError(
                "payment_operation_direction_conflict",
                "The authorization already has a different financial operation",
            )
        _validate_operation_binding(operation, payment)
        return operation

    _validate_payment_state(payment, operation_type)
    if payment.provider_account_id is None or not payment.provider_transaction_id:
        raise ConflictError(
            "payment_provider_binding_required",
            "A trusted authorization binding is required",
        )
    if payment.card_amount_minor <= 0:
        raise ConflictError(
            "invalid_provider_operation_amount",
            "The authorized card amount must be positive",
        )

    operation_id = uuid4()
    operation = PaymentProviderOperation(
        id=operation_id,
        payment_id=payment.id,
        provider_account_id=payment.provider_account_id,
        operation_type=operation_type,
        request_id=provider_operation_request_id(payment.id, operation_type),
        parent_provider_transaction_id=payment.provider_transaction_id,
        provider_tracking_id=str(operation_id),
        amount_minor=payment.card_amount_minor,
        currency=payment.currency,
        status=PaymentProviderOperationStatus.PENDING,
        attempt_count=0,
        available_at=datetime.now(UTC),
        reconciliation_status=PaymentReconciliationStatus.NOT_REQUIRED,
        reconciliation_attempt_count=0,
    )
    db.add(operation)
    await db.flush()
    add_audit(
        db,
        event_type="payment_settlement_enqueued",
        entity_type="payment_provider_operation",
        entity_id=operation.id,
        actor_user_id=payment.user_id,
        data=_audit_data(operation),
    )
    return operation


async def enqueue_refund_provider_operation(
    db: AsyncSession,
    *,
    payment: PaymentTransaction,
    refund: Refund,
    capture: PaymentProviderOperation,
    actor_user_id: UUID,
) -> PaymentProviderOperation:
    """Persist exactly one refund outbox operation without contacting the provider."""
    if not db.in_transaction():
        raise RuntimeError("Refund enqueue requires an active database transaction")
    existing = await db.scalar(
        select(PaymentProviderOperation)
        .where(PaymentProviderOperation.refund_id == refund.id)
        .with_for_update()
    )
    if existing is not None:
        _validate_refund_operation_binding(existing, payment, refund, capture)
        return existing
    if payment.status != PaymentStatus.REFUND_PENDING or refund.status != RefundStatus.APPROVED:
        raise ConflictError("refund_enqueue_state_conflict", "Refund is not ready for execution")
    _validate_refund_operation_binding_values(payment, refund, capture)
    committed = int(
        await db.scalar(
            select(func.coalesce(func.sum(Refund.amount_minor), 0)).where(
                Refund.payment_id == payment.id,
                Refund.status.in_(
                    {
                        RefundStatus.REQUESTED,
                        RefundStatus.APPROVED,
                        RefundStatus.PROVIDER_PENDING,
                        RefundStatus.SUCCEEDED,
                        RefundStatus.UNKNOWN,
                        RefundStatus.MANUAL_REVIEW,
                    }
                ),
            )
        )
        or 0
    )
    if committed <= 0 or committed > capture.amount_minor:
        raise ConflictError("refund_exceeds_capture", "Refund exceeds the captured amount")

    operation_id = uuid4()
    operation = PaymentProviderOperation(
        id=operation_id,
        payment_id=payment.id,
        provider_account_id=payment.provider_account_id,
        refund_id=refund.id,
        operation_type=PaymentProviderOperationType.REFUND,
        request_id=provider_operation_request_id(
            payment.id,
            PaymentProviderOperationType.REFUND,
            refund_id=refund.id,
        ),
        parent_provider_transaction_id=capture.provider_operation_id,
        provider_tracking_id=str(operation_id),
        amount_minor=refund.amount_minor,
        currency=refund.currency,
        status=PaymentProviderOperationStatus.PENDING,
        attempt_count=0,
        available_at=datetime.now(UTC),
        reconciliation_status=PaymentReconciliationStatus.NOT_REQUIRED,
        reconciliation_attempt_count=0,
    )
    db.add(operation)
    await db.flush()
    add_audit(
        db,
        event_type="payment_refund_provider_enqueued",
        entity_type="payment_provider_operation",
        entity_id=operation.id,
        actor_user_id=actor_user_id,
        data=_audit_data(operation),
    )
    return operation


async def execute_capture(
    db: AsyncSession,
    *,
    payment_id: UUID,
    credential_resolver: PaymentCredentialResolver,
    settings: Settings | None = None,
    http_client: PaymentHttpClient | None = None,
) -> PaymentProviderOperation:
    """Compatibility entry point backed by the durable settlement processor."""
    return await _enqueue_and_process(
        db,
        payment_id=payment_id,
        operation_type=PaymentProviderOperationType.CAPTURE,
        credential_resolver=credential_resolver,
        settings=settings,
        http_client=http_client,
    )


async def execute_void(
    db: AsyncSession,
    *,
    payment_id: UUID,
    credential_resolver: PaymentCredentialResolver,
    settings: Settings | None = None,
    http_client: PaymentHttpClient | None = None,
) -> PaymentProviderOperation:
    """Compatibility entry point backed by the durable settlement processor."""
    return await _enqueue_and_process(
        db,
        payment_id=payment_id,
        operation_type=PaymentProviderOperationType.VOID,
        credential_resolver=credential_resolver,
        settings=settings,
        http_client=http_client,
    )


async def _enqueue_and_process(
    db: AsyncSession,
    *,
    payment_id: UUID,
    operation_type: PaymentProviderOperationType,
    credential_resolver: PaymentCredentialResolver,
    settings: Settings | None,
    http_client: PaymentHttpClient | None,
) -> PaymentProviderOperation:
    config = settings or get_settings()
    async with db.begin():
        payment = await db.scalar(
            select(PaymentTransaction).where(PaymentTransaction.id == payment_id).with_for_update()
        )
        if payment is None:
            raise ConflictError("payment_not_found", "Payment not found")
        existing = await db.scalar(
            select(PaymentProviderOperation)
            .where(PaymentProviderOperation.payment_id == payment_id)
            .with_for_update()
        )
        if existing is not None:
            if existing.operation_type != operation_type:
                raise ConflictError(
                    "payment_operation_direction_conflict",
                    "The authorization already has a different financial operation",
                )
            if existing.status in {
                PaymentProviderOperationStatus.SUCCEEDED,
                PaymentProviderOperationStatus.FAILED,
            }:
                return existing
        _validate_payment_state(payment, operation_type)
        if not payment.provider_transaction_id:
            raise ConflictError(
                "provider_transaction_id_required",
                "A trusted authorization transaction is required",
            )
        if payment.provider_account_id is None:
            raise ConflictError(
                "payment_account_binding_required", "Payment account is unavailable"
            )
        account = await db.get(PaymentProviderAccount, payment.provider_account_id)
        if (
            account is None
            or account.status != PaymentProviderAccountStatus.ACTIVE
            or account.company_id != payment.company_id
            or account.external_merchant_id != payment.provider_merchant_id
        ):
            raise ConflictError("payment_account_binding_invalid", "Payment account is unavailable")
    await get_payment_provider_for_account(
        account,
        credential_resolver,
        settings=config,
        http_client=http_client,
    )
    async with db.begin():
        payment = await db.scalar(
            select(PaymentTransaction).where(PaymentTransaction.id == payment_id).with_for_update()
        )
        assert payment is not None
        operation = await enqueue_provider_operation(
            db, payment=payment, operation_type=operation_type
        )
        if operation.status == PaymentProviderOperationStatus.UNKNOWN:
            operation.available_at = datetime.now(UTC)
    await PaymentSettlementProcessor(
        db,
        credential_resolver=credential_resolver,
        settings=config,
        http_client=http_client,
        operation_id=operation.id,
    ).process_next()
    async with db.begin():
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert stored is not None
        return stored


class PaymentSettlementProcessor:
    """Claim, send, and finalize durable provider operations in separate phases."""

    def __init__(
        self,
        db: AsyncSession,
        *,
        credential_resolver: PaymentCredentialResolver,
        settings: Settings | None = None,
        http_client: PaymentHttpClient | None = None,
        operation_id: UUID | None = None,
    ) -> None:
        self.db = db
        self.credential_resolver = credential_resolver
        self.settings = settings or get_settings()
        self.http_client = http_client
        self.operation_id = operation_id

    async def claim_next(self) -> SettlementClaim | None:
        async with self.db.begin():
            return await self._claim_next(datetime.now(UTC))

    async def process_next(self, *, after_provider_call: AfterProviderCall | None = None) -> bool:
        claim = await self.claim_next()
        if claim is None:
            return False
        try:
            provider = await self._provider_for_claim(claim)
        except (DomainError, RuntimeError) as exc:
            code = exc.code if isinstance(exc, DomainError) else "provider_configuration_error"
            await self._finalize_consistency_failure(claim, code=code)
            return True
        result = await self._call_provider(provider, claim)
        if after_provider_call is not None:
            await after_provider_call()
        await self._finalize(claim, result)
        return True

    async def process_available(self, *, limit: int | None = None) -> int:
        maximum = limit or self.settings.payment_settlement_batch_size
        processed = 0
        while processed < maximum and await self.process_next():
            processed += 1
        return processed

    async def _claim_next(self, now: datetime) -> SettlementClaim | None:
        statement = select(PaymentProviderOperation).where(
            PaymentProviderOperation.reconciliation_status
            != PaymentReconciliationStatus.PROCESSING,
            or_(
                (
                    PaymentProviderOperation.status.in_(
                        [
                            PaymentProviderOperationStatus.PENDING,
                            PaymentProviderOperationStatus.UNKNOWN,
                        ]
                    )
                    & (PaymentProviderOperation.available_at <= now)
                ),
                (PaymentProviderOperation.status == PaymentProviderOperationStatus.PROCESSING)
                & (PaymentProviderOperation.lease_expires_at <= now),
            ),
        )
        if self.operation_id is not None:
            statement = statement.where(PaymentProviderOperation.id == self.operation_id)
        operation = await self.db.scalar(
            statement.order_by(
                PaymentProviderOperation.available_at, PaymentProviderOperation.created_at
            )
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if operation is None:
            return None
        payment = await self.db.scalar(
            select(PaymentTransaction)
            .where(PaymentTransaction.id == operation.payment_id)
            .with_for_update()
        )
        refund: Refund | None = None
        capture: PaymentProviderOperation | None = None
        committed_refund_minor = 0
        if operation.operation_type == PaymentProviderOperationType.REFUND:
            refund = await self.db.scalar(
                select(Refund).where(Refund.id == operation.refund_id).with_for_update()
            )
            if refund is not None and refund.capture_operation_id is not None:
                capture = await self.db.scalar(
                    select(PaymentProviderOperation)
                    .where(PaymentProviderOperation.id == refund.capture_operation_id)
                    .with_for_update()
                )
            committed_refund_minor = int(
                await self.db.scalar(
                    select(func.coalesce(func.sum(Refund.amount_minor), 0)).where(
                        Refund.payment_id == operation.payment_id,
                        Refund.status.in_(
                            {
                                RefundStatus.REQUESTED,
                                RefundStatus.APPROVED,
                                RefundStatus.PROVIDER_PENDING,
                                RefundStatus.SUCCEEDED,
                                RefundStatus.UNKNOWN,
                                RefundStatus.MANUAL_REVIEW,
                            }
                        ),
                    )
                )
                or 0
            )
        if payment is None or not self._claim_is_safe(
            operation,
            payment,
            now,
            refund=refund,
            capture=capture,
            committed_refund_minor=committed_refund_minor,
        ):
            await self._stop_automatic_retry(operation, payment, now, refund=refund)
            return None

        recovered = operation.status == PaymentProviderOperationStatus.PROCESSING
        token = str(uuid4())
        operation.status = PaymentProviderOperationStatus.PROCESSING
        operation.claim_token = token
        operation.attempt_count += 1
        operation.last_attempt_at = now
        operation.processing_started_at = operation.processing_started_at or now
        operation.lease_expires_at = now + timedelta(
            seconds=self.settings.payment_settlement_lease_seconds
        )
        operation.available_at = None
        operation.completed_at = None
        operation.updated_at = now
        if refund is not None:
            refund.status = RefundStatus.PROVIDER_PENDING
            refund.updated_at = now
        add_audit(
            self.db,
            event_type="payment_settlement_lease_recovered"
            if recovered
            else "payment_settlement_claimed",
            entity_type="payment_provider_operation",
            entity_id=operation.id,
            actor_user_id=payment.user_id,
            data=_audit_data(operation),
        )
        add_audit(
            self.db,
            event_type=(
                "payment_refund_provider_requested"
                if operation.operation_type == PaymentProviderOperationType.REFUND
                else f"payment_{operation.operation_type.value.lower()}_requested"
            ),
            entity_type="payment_provider_operation",
            entity_id=operation.id,
            actor_user_id=payment.user_id,
            data=_audit_data(operation),
        )
        return SettlementClaim(
            operation_id=operation.id,
            claim_token=token,
            payment_id=operation.payment_id,
            provider_account_id=operation.provider_account_id,
            operation_type=operation.operation_type,
            parent_provider_transaction_id=operation.parent_provider_transaction_id or "",
            amount_minor=operation.amount_minor,
            currency=operation.currency,
            tracking_id=operation.provider_tracking_id,
            request_id=operation.request_id,
            refund_id=operation.refund_id,
            refund_reason=(
                refund_provider_reason(refund.reason_code) if refund is not None else None
            ),
        )

    def _claim_is_safe(
        self,
        operation: PaymentProviderOperation,
        payment: PaymentTransaction,
        now: datetime,
        *,
        refund: Refund | None = None,
        capture: PaymentProviderOperation | None = None,
        committed_refund_minor: int = 0,
    ) -> bool:
        try:
            _validate_operation_binding(operation, payment)
            _validate_payment_state(payment, operation.operation_type)
            if operation.operation_type == PaymentProviderOperationType.REFUND:
                if refund is None or capture is None:
                    return False
                _validate_refund_operation_binding(operation, payment, refund, capture)
                if committed_refund_minor <= 0 or committed_refund_minor > capture.amount_minor:
                    return False
        except ConflictError:
            return False
        if operation.attempt_count >= self.settings.payment_settlement_max_attempts:
            return False
        if (
            operation.processing_started_at is not None
            and (now - operation.processing_started_at).total_seconds()
            >= self.settings.payment_settlement_idempotency_safety_seconds
        ):
            return False
        return True

    async def _stop_automatic_retry(
        self,
        operation: PaymentProviderOperation,
        payment: PaymentTransaction | None,
        now: datetime,
        *,
        refund: Refund | None = None,
    ) -> None:
        operation.status = PaymentProviderOperationStatus.UNKNOWN
        operation.available_at = None
        operation.lease_expires_at = None
        operation.claim_token = None
        operation.unknown_since = operation.unknown_since or now
        operation.reconciliation_status = PaymentReconciliationStatus.PENDING
        operation.next_reconciliation_at = now
        operation.reconciliation_lease_expires_at = None
        operation.reconciliation_claim_token = None
        operation.last_error_code = "automatic_retry_stopped"
        operation.updated_at = now
        if refund is not None:
            refund.status = RefundStatus.UNKNOWN
            refund.updated_at = now
        if payment is not None and payment.status in {
            PaymentStatus.CAPTURE_PENDING,
            PaymentStatus.CANCEL_PENDING,
        }:
            PaymentStateMachine.transition(
                payment,
                expected_status=payment.status,
                new_status=PaymentStatus.MANUAL_REVIEW,
                db=self.db,
                failure_code="settlement_outcome_unknown",
                failure_message="Payment settlement requires support review",
            )
        if payment is not None:
            from app.modules.wash_sessions.top_up_service import (
                synchronize_top_up_with_payment,
            )

            await synchronize_top_up_with_payment(self.db, payment)
        add_audit(
            self.db,
            event_type="payment_settlement_retry_stopped",
            entity_type="payment_provider_operation",
            entity_id=operation.id,
            actor_user_id=payment.user_id if payment is not None else None,
            data=_audit_data(operation),
        )

    async def _provider_for_claim(self, claim: SettlementClaim) -> PaymentProvider:
        async with self.db.begin():
            account = await self.db.get(PaymentProviderAccount, claim.provider_account_id)
            payment = await self.db.get(PaymentTransaction, claim.payment_id)
            if account is None or payment is None:
                raise ConflictError("settlement_binding_missing", "Settlement binding is missing")
            if account.status != PaymentProviderAccountStatus.ACTIVE:
                raise ConflictError("payment_account_inactive", "Payment account is unavailable")
            if (
                account.company_id != payment.company_id
                or payment.provider_account_id != account.id
            ):
                raise ConflictError(
                    "payment_account_binding_invalid", "Payment account is unavailable"
                )
            if payment.provider_merchant_id != account.external_merchant_id:
                raise ConflictError(
                    "payment_merchant_binding_invalid", "Payment account is unavailable"
                )
            if claim.operation_type == PaymentProviderOperationType.REFUND and (
                account.provider != "bepaid"
                or account.provider_mode != PaymentProviderAccountMode.SANDBOX
            ):
                raise ConflictError(
                    "refund_provider_unavailable",
                    "Refund execution requires the bound bePaid sandbox account",
                )
        return await get_payment_provider_for_account(
            account,
            self.credential_resolver,
            settings=self.settings,
            http_client=self.http_client,
        )

    async def _call_provider(
        self, provider: PaymentProvider, claim: SettlementClaim
    ) -> ProviderResult:
        logger.info(
            "payment_settlement_provider_call",
            payment_id=str(claim.payment_id),
            payment_operation_id=str(claim.operation_id),
            provider_account_id=str(claim.provider_account_id),
            operation_type=claim.operation_type.value,
            request_id=claim.request_id,
            amount_minor=claim.amount_minor,
            refund_id=str(claim.refund_id) if claim.refund_id is not None else None,
            capture_provider_uid=claim.parent_provider_transaction_id,
        )
        try:
            if claim.operation_type == PaymentProviderOperationType.CAPTURE:
                return await provider.capture(
                    provider_transaction_id=claim.parent_provider_transaction_id,
                    amount_minor=claim.amount_minor,
                    currency=claim.currency,
                    tracking_id=claim.tracking_id,
                    request_id=claim.request_id,
                )
            if claim.operation_type == PaymentProviderOperationType.VOID:
                return await provider.void_authorization(
                    provider_transaction_id=claim.parent_provider_transaction_id,
                    amount_minor=claim.amount_minor,
                    currency=claim.currency,
                    tracking_id=claim.tracking_id,
                    request_id=claim.request_id,
                )
            if claim.refund_reason is None:
                raise ConflictError("refund_reason_missing", "Refund reason is unavailable")
            return await provider.refund(
                parent_provider_transaction_id=claim.parent_provider_transaction_id,
                amount_minor=claim.amount_minor,
                currency=claim.currency,
                tracking_id=claim.tracking_id,
                request_id=claim.request_id,
                reason=claim.refund_reason,
            )
        except ProviderError as exc:
            return _provider_error_result(claim.operation_type, exc)

    async def _finalize(self, claim: SettlementClaim, result: ProviderResult) -> None:
        async with self.db.begin():
            operation = await self.db.scalar(
                select(PaymentProviderOperation)
                .where(PaymentProviderOperation.id == claim.operation_id)
                .with_for_update()
            )
            payment = await self.db.scalar(
                select(PaymentTransaction)
                .where(PaymentTransaction.id == claim.payment_id)
                .with_for_update()
            )
            if operation is None or payment is None:
                return
            if (
                operation.status != PaymentProviderOperationStatus.PROCESSING
                or operation.claim_token != claim.claim_token
            ):
                logger.warning(
                    "payment_settlement_stale_finalize_ignored",
                    payment_operation_id=str(claim.operation_id),
                )
                return

            refund: Refund | None = None
            capture: PaymentProviderOperation | None = None
            committed_refund_minor = 0
            if operation.operation_type == PaymentProviderOperationType.REFUND:
                refund = await self.db.scalar(
                    select(Refund).where(Refund.id == operation.refund_id).with_for_update()
                )
                if refund is not None and refund.capture_operation_id is not None:
                    capture = await self.db.scalar(
                        select(PaymentProviderOperation)
                        .where(PaymentProviderOperation.id == refund.capture_operation_id)
                        .with_for_update()
                    )
                committed_refund_minor = int(
                    await self.db.scalar(
                        select(func.coalesce(func.sum(Refund.amount_minor), 0)).where(
                            Refund.payment_id == payment.id,
                            Refund.status.in_(
                                {
                                    RefundStatus.REQUESTED,
                                    RefundStatus.APPROVED,
                                    RefundStatus.PROVIDER_PENDING,
                                    RefundStatus.SUCCEEDED,
                                    RefundStatus.UNKNOWN,
                                    RefundStatus.MANUAL_REVIEW,
                                }
                            ),
                        )
                    )
                    or 0
                )
                try:
                    if refund is None or capture is None:
                        raise ConflictError(
                            "refund_binding_missing", "Refund binding is unavailable"
                        )
                    _validate_refund_operation_binding(operation, payment, refund, capture)
                except ConflictError:
                    await self._stop_automatic_retry(
                        operation, payment, datetime.now(UTC), refund=refund
                    )
                    if payment.status == PaymentStatus.REFUND_PENDING:
                        PaymentStateMachine.transition(
                            payment,
                            expected_status=PaymentStatus.REFUND_PENDING,
                            new_status=PaymentStatus.MANUAL_REVIEW,
                            db=self.db,
                            failure_code="refund_execution_binding_invalid",
                            failure_message="Refund execution requires support review",
                        )
                    if refund is not None:
                        refund.status = RefundStatus.MANUAL_REVIEW
                    return

            now = datetime.now(UTC)
            if (
                operation.operation_type == PaymentProviderOperationType.REFUND
                and result.outcome == ProviderOperationOutcome.SUCCEEDED
                and (
                    result.provider_operation_id is None
                    or not isinstance(result, RefundResult)
                    or result.refunded_amount_minor != operation.amount_minor
                )
            ):
                result = RefundResult(
                    outcome=ProviderOperationOutcome.UNKNOWN,
                    code="refund_provider_evidence_invalid",
                    provider_request_id=result.provider_request_id,
                )
            if (
                result.provider_operation_id is not None
                and operation.provider_operation_id is not None
                and operation.provider_operation_id != result.provider_operation_id
            ):
                await self._stop_automatic_retry(operation, payment, now, refund=refund)
                operation.last_error_code = "provider_operation_id_conflict"
                payment.failure_code = "settlement_reconciliation_mismatch"
                return
            if result.provider_operation_id is not None:
                operation.provider_operation_id = result.provider_operation_id
            operation.provider_status = result.provider_status
            operation.last_error_code = result.code
            operation.lease_expires_at = None
            operation.claim_token = None
            operation.updated_at = now
            if result.outcome == ProviderOperationOutcome.SUCCEEDED:
                operation.status = PaymentProviderOperationStatus.SUCCEEDED
                operation.reconciliation_status = PaymentReconciliationStatus.RESOLVED
                operation.next_reconciliation_at = None
                operation.available_at = None
                operation.completed_at = now
                expected, target = _success_transition(operation.operation_type)
                PaymentStateMachine.transition(
                    payment, expected_status=expected, new_status=target, db=self.db
                )
                if refund is not None:
                    refund.status = RefundStatus.SUCCEEDED
                    refund.provider_refund_id = result.provider_operation_id
                    refund.updated_at = now
                suffix = "succeeded"
                settlement_event = "payment_settlement_succeeded"
            elif result.outcome == ProviderOperationOutcome.REJECTED:
                operation.status = PaymentProviderOperationStatus.FAILED
                operation.reconciliation_status = PaymentReconciliationStatus.RESOLVED
                operation.next_reconciliation_at = None
                operation.available_at = None
                operation.completed_at = now
                expected, _ = _success_transition(operation.operation_type)
                PaymentStateMachine.transition(
                    payment,
                    expected_status=expected,
                    new_status=PaymentStatus.MANUAL_REVIEW,
                    db=self.db,
                    failure_code=(
                        "capture_rejected_after_service_delivery"
                        if operation.operation_type == PaymentProviderOperationType.CAPTURE
                        else (
                            "authorization_void_rejected"
                            if operation.operation_type == PaymentProviderOperationType.VOID
                            else "refund_provider_rejected"
                        )
                    ),
                    failure_message="Payment settlement requires support review",
                )
                if refund is not None:
                    refund.status = RefundStatus.FAILED
                    refund.updated_at = now
                suffix = "failed"
                settlement_event = "payment_settlement_failed"
            else:
                operation.status = PaymentProviderOperationStatus.UNKNOWN
                operation.reconciliation_status = PaymentReconciliationStatus.PENDING
                operation.completed_at = None
                operation.unknown_since = operation.unknown_since or now
                if refund is not None:
                    refund.status = RefundStatus.UNKNOWN
                    refund.updated_at = now
                if self._claim_is_safe(
                    operation,
                    payment,
                    now,
                    refund=refund,
                    capture=capture,
                    committed_refund_minor=committed_refund_minor,
                ):
                    operation.available_at = now + self._retry_delay(operation)
                    operation.next_reconciliation_at = now
                    suffix = "unknown_retry_scheduled"
                    settlement_event = "payment_settlement_retry_scheduled"
                else:
                    await self._stop_automatic_retry(operation, payment, now, refund=refund)
                    suffix = "unknown"
                    settlement_event = "payment_settlement_unknown"
            from app.modules.wash_sessions.top_up_service import (
                synchronize_top_up_with_payment,
            )

            await synchronize_top_up_with_payment(self.db, payment)
            add_audit(
                self.db,
                event_type=(
                    f"payment_refund_provider_{'unknown' if 'unknown' in suffix else suffix}"
                    if operation.operation_type == PaymentProviderOperationType.REFUND
                    else f"payment_{operation.operation_type.value.lower()}_{suffix}"
                ),
                entity_type="payment_provider_operation",
                entity_id=operation.id,
                actor_user_id=payment.user_id,
                data=_audit_data(operation),
            )
            add_audit(
                self.db,
                event_type=settlement_event,
                entity_type="payment_provider_operation",
                entity_id=operation.id,
                actor_user_id=payment.user_id,
                data=_audit_data(operation),
            )
        logger.info(
            "payment_settlement_finalized",
            payment_id=str(claim.payment_id),
            payment_operation_id=str(claim.operation_id),
            result=result.outcome.value,
            provider_code=result.code,
        )

    async def _finalize_consistency_failure(self, claim: SettlementClaim, *, code: str) -> None:
        async with self.db.begin():
            operation = await self.db.scalar(
                select(PaymentProviderOperation)
                .where(PaymentProviderOperation.id == claim.operation_id)
                .with_for_update()
            )
            payment = await self.db.scalar(
                select(PaymentTransaction)
                .where(PaymentTransaction.id == claim.payment_id)
                .with_for_update()
            )
            if operation is None or payment is None or operation.claim_token != claim.claim_token:
                return
            refund = (
                await self.db.scalar(
                    select(Refund).where(Refund.id == operation.refund_id).with_for_update()
                )
                if operation.operation_type == PaymentProviderOperationType.REFUND
                else None
            )
            now = datetime.now(UTC)
            operation.status = PaymentProviderOperationStatus.FAILED
            operation.reconciliation_status = PaymentReconciliationStatus.RESOLVED
            operation.next_reconciliation_at = None
            operation.last_error_code = code
            operation.claim_token = None
            operation.lease_expires_at = None
            operation.available_at = None
            operation.completed_at = now
            operation.updated_at = now
            if refund is not None:
                refund.status = RefundStatus.MANUAL_REVIEW
                refund.updated_at = now
            if payment.status in {
                PaymentStatus.CAPTURE_PENDING,
                PaymentStatus.CANCEL_PENDING,
                PaymentStatus.REFUND_PENDING,
            }:
                PaymentStateMachine.transition(
                    payment,
                    expected_status=payment.status,
                    new_status=PaymentStatus.MANUAL_REVIEW,
                    db=self.db,
                    failure_code="settlement_configuration_invalid",
                    failure_message="Payment settlement requires support review",
                )
            from app.modules.wash_sessions.top_up_service import (
                synchronize_top_up_with_payment,
            )

            await synchronize_top_up_with_payment(self.db, payment)
            add_audit(
                self.db,
                event_type="payment_settlement_configuration_failed",
                entity_type="payment_provider_operation",
                entity_id=operation.id,
                actor_user_id=payment.user_id,
                data=_audit_data(operation),
            )

    def _retry_delay(self, operation: PaymentProviderOperation) -> timedelta:
        exponential = self.settings.payment_settlement_base_backoff_seconds * (
            2 ** max(operation.attempt_count - 1, 0)
        )
        bounded = min(exponential, self.settings.payment_settlement_max_backoff_seconds)
        jitter = operation.id.int % max(bounded // 4 + 1, 1)
        return timedelta(
            seconds=min(bounded + jitter, self.settings.payment_settlement_max_backoff_seconds)
        )


def _validate_payment_state(
    payment: PaymentTransaction, operation_type: PaymentProviderOperationType
) -> None:
    expected = {
        PaymentProviderOperationType.CAPTURE: PaymentStatus.CAPTURE_PENDING,
        PaymentProviderOperationType.VOID: PaymentStatus.CANCEL_PENDING,
        PaymentProviderOperationType.REFUND: PaymentStatus.REFUND_PENDING,
    }[operation_type]
    if payment.status != expected:
        raise ConflictError(
            "payment_operation_state_conflict",
            f"Payment state does not allow {operation_type.value.lower()}",
        )


def _validate_operation_binding(
    operation: PaymentProviderOperation, payment: PaymentTransaction
) -> None:
    expected_request_id = provider_operation_request_id(
        payment.id,
        operation.operation_type,
        refund_id=operation.refund_id,
    )
    if (
        operation.provider_account_id != payment.provider_account_id
        or operation.currency != payment.currency
        or operation.provider_tracking_id != str(operation.id)
        or operation.request_id != expected_request_id
        or (
            operation.operation_type != PaymentProviderOperationType.REFUND
            and (
                operation.refund_id is not None
                or operation.parent_provider_transaction_id != payment.provider_transaction_id
                or operation.amount_minor != payment.card_amount_minor
            )
        )
        or (
            operation.operation_type == PaymentProviderOperationType.REFUND
            and operation.refund_id is None
        )
    ):
        raise ConflictError(
            "payment_operation_binding_invalid", "The financial operation binding is inconsistent"
        )


def _validate_refund_operation_binding_values(
    payment: PaymentTransaction,
    refund: Refund,
    capture: PaymentProviderOperation,
) -> None:
    if (
        payment.provider_account_id is None
        or payment.status != PaymentStatus.REFUND_PENDING
        or refund.payment_id != payment.id
        or refund.capture_operation_id != capture.id
        or refund.provider_account_id != payment.provider_account_id
        or refund.amount_minor <= 0
        or refund.amount_minor != capture.amount_minor
        or refund.currency != payment.currency
        or capture.payment_id != payment.id
        or capture.provider_account_id != payment.provider_account_id
        or capture.operation_type != PaymentProviderOperationType.CAPTURE
        or capture.status != PaymentProviderOperationStatus.SUCCEEDED
        or not capture.provider_operation_id
    ):
        raise ConflictError(
            "refund_operation_binding_invalid",
            "The refund financial binding is inconsistent",
        )


def _validate_refund_operation_binding(
    operation: PaymentProviderOperation,
    payment: PaymentTransaction,
    refund: Refund,
    capture: PaymentProviderOperation,
) -> None:
    _validate_operation_binding(operation, payment)
    _validate_refund_operation_binding_values(payment, refund, capture)
    if (
        operation.operation_type != PaymentProviderOperationType.REFUND
        or operation.refund_id != refund.id
        or operation.parent_provider_transaction_id != capture.provider_operation_id
        or operation.amount_minor != refund.amount_minor
        or operation.currency != refund.currency
    ):
        raise ConflictError(
            "refund_operation_binding_invalid",
            "The refund financial binding is inconsistent",
        )


def _provider_error_result(
    operation_type: PaymentProviderOperationType, error: ProviderError
) -> ProviderResult:
    outcome = (
        ProviderOperationOutcome.UNKNOWN if error.ambiguous else ProviderOperationOutcome.REJECTED
    )
    if operation_type == PaymentProviderOperationType.CAPTURE:
        return CaptureResult(
            outcome=outcome, code=error.code, provider_request_id=error.provider_request_id
        )
    if operation_type == PaymentProviderOperationType.VOID:
        return VoidResult(
            outcome=outcome, code=error.code, provider_request_id=error.provider_request_id
        )
    return RefundResult(
        outcome=outcome, code=error.code, provider_request_id=error.provider_request_id
    )


def _success_transition(
    operation_type: PaymentProviderOperationType,
) -> tuple[PaymentStatus, PaymentStatus]:
    if operation_type == PaymentProviderOperationType.CAPTURE:
        return PaymentStatus.CAPTURE_PENDING, PaymentStatus.PAID
    if operation_type == PaymentProviderOperationType.VOID:
        return PaymentStatus.CANCEL_PENDING, PaymentStatus.CANCELLED
    return PaymentStatus.REFUND_PENDING, PaymentStatus.REFUNDED


def _audit_data(operation: PaymentProviderOperation) -> dict[str, object]:
    return {
        "payment_id": str(operation.payment_id),
        "provider_account_id": str(operation.provider_account_id),
        "refund_id": str(operation.refund_id) if operation.refund_id is not None else None,
        "operation_id": str(operation.id),
        "operation_type": operation.operation_type.value,
        "amount_minor": operation.amount_minor,
        "request_id": operation.request_id,
        "provider_tracking_id": operation.provider_tracking_id,
        "provider_operation_id": operation.provider_operation_id,
        "provider_status": operation.provider_status,
        "provider_code": operation.last_error_code,
        "attempt_count": operation.attempt_count,
    }
