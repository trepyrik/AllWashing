from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4, uuid5

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import PaymentProviderMode, Settings, get_settings
from app.core.errors import ConflictError, NotFoundError
from app.integrations.payment_provider.base import (
    CaptureResult,
    PaymentProvider,
    ProviderOperationOutcome,
    VoidResult,
)
from app.integrations.payment_provider.errors import ProviderError
from app.integrations.payment_provider.factory import get_payment_provider_for_account
from app.integrations.payment_provider.http import PaymentHttpClient
from app.modules.audit.service import add_audit
from app.modules.payment_accounts.credentials import PaymentCredentialResolver
from app.modules.payment_accounts.errors import (
    PaymentAccountDisabled,
    PaymentAccountEnvironmentMismatch,
    PaymentAccountSuspended,
)
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payments.models import (
    PaymentProviderOperation,
    PaymentProviderOperationStatus,
    PaymentProviderOperationType,
    PaymentStatus,
    PaymentTransaction,
)
from app.modules.payments.state_machine import PaymentStateMachine

logger = structlog.get_logger()

_OPERATION_REQUEST_NAMESPACE = UUID("673d19dd-6942-4dfa-a3da-ec31f15c4f1e")
type ProviderResult = CaptureResult | VoidResult


@dataclass(frozen=True)
class _PreparedOperation:
    operation_id: UUID
    operation_type: PaymentProviderOperationType
    provider: PaymentProvider | None
    provider_transaction_id: str
    amount_minor: int
    currency: str
    tracking_id: str
    request_id: str
    terminal: bool


def provider_operation_request_id(
    payment_id: UUID, operation_type: PaymentProviderOperationType
) -> str:
    """Return a stable provider RequestID for one logical financial operation."""
    return str(uuid5(_OPERATION_REQUEST_NAMESPACE, f"{payment_id}:{operation_type.value}:v1"))


async def execute_capture(
    db: AsyncSession,
    *,
    payment_id: UUID,
    credential_resolver: PaymentCredentialResolver,
    settings: Settings | None = None,
    http_client: PaymentHttpClient | None = None,
) -> PaymentProviderOperation:
    return await _execute(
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
    return await _execute(
        db,
        payment_id=payment_id,
        operation_type=PaymentProviderOperationType.VOID,
        credential_resolver=credential_resolver,
        settings=settings,
        http_client=http_client,
    )


async def _execute(
    db: AsyncSession,
    *,
    payment_id: UUID,
    operation_type: PaymentProviderOperationType,
    credential_resolver: PaymentCredentialResolver,
    settings: Settings | None,
    http_client: PaymentHttpClient | None,
) -> PaymentProviderOperation:
    prepared = await _prepare(
        db,
        payment_id=payment_id,
        operation_type=operation_type,
        credential_resolver=credential_resolver,
        settings=settings or get_settings(),
        http_client=http_client,
    )
    if prepared.terminal:
        async with db.begin():
            operation = await db.get(PaymentProviderOperation, prepared.operation_id)
            assert operation is not None
            return operation

    logger.info(
        "payment_provider_operation_requested",
        request_id=prepared.request_id,
        payment_id=str(payment_id),
        payment_operation_id=str(prepared.operation_id),
        operation_type=prepared.operation_type.value,
        amount_minor=prepared.amount_minor,
    )
    assert prepared.provider is not None
    try:
        if operation_type == PaymentProviderOperationType.CAPTURE:
            result: ProviderResult = await prepared.provider.capture(
                provider_transaction_id=prepared.provider_transaction_id,
                amount_minor=prepared.amount_minor,
                currency=prepared.currency,
                tracking_id=prepared.tracking_id,
                request_id=prepared.request_id,
            )
        else:
            result = await prepared.provider.void_authorization(
                provider_transaction_id=prepared.provider_transaction_id,
                amount_minor=prepared.amount_minor,
                currency=prepared.currency,
                tracking_id=prepared.tracking_id,
                request_id=prepared.request_id,
            )
    except ProviderError as exc:
        result = _provider_error_result(operation_type, exc)
    return await _finalize(db, payment_id=payment_id, prepared=prepared, result=result)


async def _prepare(
    db: AsyncSession,
    *,
    payment_id: UUID,
    operation_type: PaymentProviderOperationType,
    credential_resolver: PaymentCredentialResolver,
    settings: Settings,
    http_client: PaymentHttpClient | None,
) -> _PreparedOperation:
    async with db.begin():
        payment = await db.scalar(
            select(PaymentTransaction).where(PaymentTransaction.id == payment_id).with_for_update()
        )
        if payment is None:
            raise NotFoundError("payment_not_found", "Payment not found")
        account = await _bound_account(db, payment, settings)
        provider = await get_payment_provider_for_account(
            account,
            credential_resolver,
            settings=settings,
            http_client=http_client,
        )
        existing = await db.scalar(
            select(PaymentProviderOperation)
            .where(PaymentProviderOperation.payment_id == payment.id)
            .with_for_update()
        )
        if existing is not None:
            if existing.operation_type != operation_type:
                raise ConflictError(
                    "payment_operation_direction_conflict",
                    "The authorization already has a different financial operation",
                )
            _validate_operation_binding(existing, payment)
            terminal = existing.status in {
                PaymentProviderOperationStatus.SUCCEEDED,
                PaymentProviderOperationStatus.FAILED,
            }
            if terminal:
                return _prepared(existing, payment, provider=None, terminal=True)
            operation = existing
        else:
            _validate_operation_state(payment, operation_type)
            if not payment.provider_transaction_id:
                raise ConflictError(
                    "provider_transaction_id_required",
                    "A trusted authorization transaction is required",
                )
            if payment.card_amount_minor <= 0:
                raise ConflictError(
                    "invalid_provider_operation_amount",
                    "The authorized card amount must be positive",
                )
            operation = PaymentProviderOperation(
                id=uuid4(),
                payment_id=payment.id,
                provider_account_id=account.id,
                operation_type=operation_type,
                request_id=provider_operation_request_id(payment.id, operation_type),
                amount_minor=payment.card_amount_minor,
                currency=payment.currency,
                status=PaymentProviderOperationStatus.PENDING,
                attempt_count=0,
            )
            db.add(operation)
            await db.flush()

        _validate_operation_state(payment, operation_type)
        operation.status = PaymentProviderOperationStatus.PROCESSING
        operation.attempt_count += 1
        operation.updated_at = datetime.now(UTC)
        operation.completed_at = None
        add_audit(
            db,
            event_type=f"payment_{operation_type.value.lower()}_requested",
            entity_type="payment_provider_operation",
            entity_id=operation.id,
            actor_user_id=payment.user_id,
            data=_audit_data(operation),
        )
        return _prepared(operation, payment, provider=provider, terminal=False)


async def _bound_account(
    db: AsyncSession, payment: PaymentTransaction, settings: Settings
) -> PaymentProviderAccount:
    if payment.provider_account_id is None:
        raise ConflictError("payment_account_binding_required", "Payment account is unavailable")
    account = await db.scalar(
        select(PaymentProviderAccount)
        .where(PaymentProviderAccount.id == payment.provider_account_id)
        .with_for_update()
    )
    if account is None or account.company_id != payment.company_id:
        raise ConflictError("payment_account_binding_invalid", "Payment account is unavailable")
    if account.status == PaymentProviderAccountStatus.SUSPENDED:
        raise PaymentAccountSuspended()
    if account.status == PaymentProviderAccountStatus.DISABLED:
        raise PaymentAccountDisabled()
    if account.status != PaymentProviderAccountStatus.ACTIVE:
        raise ConflictError("payment_account_inactive", "Payment account is unavailable")
    if (
        payment.provider != "bepaid"
        or account.provider != "bepaid"
        or account.provider_mode != PaymentProviderAccountMode.SANDBOX
        or settings.payment_provider_mode != PaymentProviderMode.SANDBOX
        or settings.is_production
    ):
        raise PaymentAccountEnvironmentMismatch()
    if payment.provider_merchant_id != account.external_merchant_id:
        raise ConflictError("payment_merchant_binding_invalid", "Payment account is unavailable")
    return account


def _validate_operation_state(
    payment: PaymentTransaction, operation_type: PaymentProviderOperationType
) -> None:
    expected = (
        PaymentStatus.CAPTURE_PENDING
        if operation_type == PaymentProviderOperationType.CAPTURE
        else PaymentStatus.CANCEL_PENDING
    )
    if payment.status != expected:
        raise ConflictError(
            "payment_operation_state_conflict",
            f"Payment state does not allow {operation_type.value.lower()}",
        )


def _validate_operation_binding(
    operation: PaymentProviderOperation, payment: PaymentTransaction
) -> None:
    if (
        operation.provider_account_id != payment.provider_account_id
        or operation.amount_minor != payment.card_amount_minor
        or operation.currency != payment.currency
        or operation.request_id
        != provider_operation_request_id(payment.id, operation.operation_type)
    ):
        raise ConflictError(
            "payment_operation_binding_invalid",
            "The financial operation binding is inconsistent",
        )


def _prepared(
    operation: PaymentProviderOperation,
    payment: PaymentTransaction,
    *,
    provider: PaymentProvider | None,
    terminal: bool,
) -> _PreparedOperation:
    return _PreparedOperation(
        operation_id=operation.id,
        operation_type=operation.operation_type,
        provider=provider,
        provider_transaction_id=payment.provider_transaction_id or "",
        amount_minor=operation.amount_minor,
        currency=operation.currency,
        tracking_id=str(operation.id),
        request_id=operation.request_id,
        terminal=terminal,
    )


def _provider_error_result(
    operation_type: PaymentProviderOperationType, error: ProviderError
) -> ProviderResult:
    outcome = (
        ProviderOperationOutcome.UNKNOWN if error.ambiguous else ProviderOperationOutcome.REJECTED
    )
    if operation_type == PaymentProviderOperationType.CAPTURE:
        return CaptureResult(
            outcome=outcome,
            code=error.code,
            provider_request_id=error.provider_request_id,
        )
    return VoidResult(
        outcome=outcome,
        code=error.code,
        provider_request_id=error.provider_request_id,
    )


async def _finalize(
    db: AsyncSession,
    *,
    payment_id: UUID,
    prepared: _PreparedOperation,
    result: ProviderResult,
) -> PaymentProviderOperation:
    async with db.begin():
        payment = await db.scalar(
            select(PaymentTransaction).where(PaymentTransaction.id == payment_id).with_for_update()
        )
        operation = await db.scalar(
            select(PaymentProviderOperation)
            .where(PaymentProviderOperation.id == prepared.operation_id)
            .with_for_update()
        )
        assert payment is not None and operation is not None
        if operation.status == PaymentProviderOperationStatus.SUCCEEDED:
            return operation

        now = datetime.now(UTC)
        operation.provider_operation_id = result.provider_operation_id
        operation.provider_status = result.provider_status
        operation.last_error_code = result.code
        operation.updated_at = now
        if result.outcome == ProviderOperationOutcome.SUCCEEDED:
            operation.status = PaymentProviderOperationStatus.SUCCEEDED
            operation.completed_at = now
            expected, target = _success_transition(prepared.operation_type)
            PaymentStateMachine.transition(
                payment,
                expected_status=expected,
                new_status=target,
                db=db,
            )
            suffix = "succeeded"
        elif result.outcome == ProviderOperationOutcome.REJECTED:
            operation.status = PaymentProviderOperationStatus.FAILED
            operation.completed_at = now
            expected, _ = _success_transition(prepared.operation_type)
            PaymentStateMachine.transition(
                payment,
                expected_status=expected,
                new_status=PaymentStatus.MANUAL_REVIEW,
                db=db,
                failure_code=(
                    "capture_rejected_after_service_delivery"
                    if prepared.operation_type == PaymentProviderOperationType.CAPTURE
                    else "authorization_void_rejected"
                ),
                failure_message="Payment operation requires support review",
            )
            suffix = "failed"
        else:
            operation.status = PaymentProviderOperationStatus.UNKNOWN
            operation.completed_at = None
            suffix = "unknown"

        add_audit(
            db,
            event_type=f"payment_{prepared.operation_type.value.lower()}_{suffix}",
            entity_type="payment_provider_operation",
            entity_id=operation.id,
            actor_user_id=payment.user_id,
            data=_audit_data(operation),
        )
    logger.info(
        "payment_provider_operation_completed",
        request_id=operation.request_id,
        payment_id=str(payment_id),
        payment_operation_id=str(operation.id),
        provider_account_id=str(operation.provider_account_id),
        provider_operation_id=operation.provider_operation_id,
        operation_type=operation.operation_type.value,
        amount_minor=operation.amount_minor,
        result=operation.status.value,
        provider_code=operation.last_error_code,
    )
    return operation


def _success_transition(
    operation_type: PaymentProviderOperationType,
) -> tuple[PaymentStatus, PaymentStatus]:
    if operation_type == PaymentProviderOperationType.CAPTURE:
        return PaymentStatus.CAPTURE_PENDING, PaymentStatus.PAID
    return PaymentStatus.CANCEL_PENDING, PaymentStatus.CANCELLED


def _audit_data(operation: PaymentProviderOperation) -> dict[str, object]:
    return {
        "payment_id": str(operation.payment_id),
        "provider_account_id": str(operation.provider_account_id),
        "operation_id": str(operation.id),
        "operation_type": operation.operation_type.value,
        "amount_minor": operation.amount_minor,
        "request_id": operation.request_id,
        "provider_operation_id": operation.provider_operation_id,
        "provider_status": operation.provider_status,
        "provider_code": operation.last_error_code,
    }
