import hashlib
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.correlation import current_or_create_request_id
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.modules.audit.service import add_audit
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payments.invariants import validate_refund_amount
from app.modules.payments.models import (
    PaymentProviderOperation,
    PaymentProviderOperationStatus,
    PaymentProviderOperationType,
    PaymentReconciliationStatus,
    PaymentStatus,
    PaymentTransaction,
    Refund,
    RefundStatus,
)
from app.modules.payments.provider_operations import enqueue_refund_provider_operation
from app.modules.payments.schemas import RefundCreate
from app.modules.payments.state_machine import PaymentStateMachine
from app.modules.users.models import User, UserRole

REFUND_ADMIN_ROLES = frozenset({UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN})
REFUND_COMMITTED_STATUSES = frozenset(
    {
        RefundStatus.REQUESTED,
        RefundStatus.APPROVED,
        RefundStatus.PROVIDER_PENDING,
        RefundStatus.SUCCEEDED,
        RefundStatus.UNKNOWN,
        RefundStatus.MANUAL_REVIEW,
    }
)
REFUND_ACTIVE_STATUSES = REFUND_COMMITTED_STATUSES - {RefundStatus.SUCCEEDED}


def refund_request_hash(payment_id: UUID, payload: RefundCreate) -> str:
    canonical = f"{payment_id}:{payload.model_dump_json(exclude_none=False)}"
    return hashlib.sha256(canonical.encode()).hexdigest()


def refundable_amount(*, captured_amount_minor: int, committed_refund_minor: int) -> int:
    amount = captured_amount_minor - committed_refund_minor
    if amount < 0:
        raise ConflictError("refund_ledger_invalid", "Refund ledger exceeds captured amount")
    return amount


def _require_refund_admin(actor: User) -> None:
    if actor.role not in REFUND_ADMIN_ROLES:
        raise ForbiddenError("refund_forbidden", "Refund approval requires platform administration")


async def _by_idempotency(db: AsyncSession, key: str) -> Refund | None:
    return cast(Refund | None, await db.scalar(select(Refund).where(Refund.idempotency_key == key)))


async def _active_refund(db: AsyncSession, payment_id: UUID) -> Refund | None:
    return cast(
        Refund | None,
        await db.scalar(
            select(Refund)
            .where(
                Refund.payment_id == payment_id,
                Refund.status.in_(REFUND_ACTIVE_STATUSES),
            )
            .with_for_update()
        ),
    )


def _validate_idempotent_refund(
    refund: Refund,
    *,
    payment_id: UUID,
    request_hash: str,
) -> Refund:
    if refund.payment_id != payment_id or refund.request_hash != request_hash:
        raise ConflictError(
            "idempotency_key_reused", "Idempotency-Key was used with another refund payload"
        )
    return refund


def _validate_capture_binding(
    payment: PaymentTransaction,
    capture: PaymentProviderOperation | None,
    account: PaymentProviderAccount | None,
) -> PaymentProviderOperation:
    if (
        account is None
        or account.status != PaymentProviderAccountStatus.ACTIVE
        or account.provider != "bepaid"
        or account.provider_mode != PaymentProviderAccountMode.SANDBOX
        or payment.provider_account_id != account.id
        or payment.company_id != account.company_id
        or payment.provider != account.provider
        or payment.provider_merchant_id != account.external_merchant_id
    ):
        raise ConflictError(
            "refund_provider_binding_invalid", "Payment provider binding is invalid"
        )
    if (
        capture is None
        or capture.operation_type != PaymentProviderOperationType.CAPTURE
        or capture.status != PaymentProviderOperationStatus.SUCCEEDED
        or not capture.provider_operation_id
        or capture.provider_account_id != payment.provider_account_id
        or capture.parent_provider_transaction_id != payment.provider_transaction_id
        or capture.amount_minor <= 0
        or capture.amount_minor != payment.card_amount_minor
        or capture.currency != payment.currency
        or capture.provider_tracking_id != str(capture.id)
    ):
        raise ConflictError(
            "refund_capture_binding_invalid", "A trusted successful capture is required"
        )
    return capture


async def create_full_refund(
    db: AsyncSession,
    *,
    payment_id: UUID,
    actor: User,
    payload: RefundCreate,
    idempotency_key: str,
) -> Refund:
    """Approve one full refund without issuing a provider financial request."""
    _require_refund_admin(actor)
    request_hash = refund_request_hash(payment_id, payload)
    request_id = current_or_create_request_id()
    now = datetime.now(UTC)
    async with db.begin():
        existing = await _by_idempotency(db, idempotency_key)
        if existing is not None:
            return _validate_idempotent_refund(
                existing,
                payment_id=payment_id,
                request_hash=request_hash,
            )
        payment = await db.scalar(
            select(PaymentTransaction).where(PaymentTransaction.id == payment_id).with_for_update()
        )
        if payment is None:
            raise NotFoundError("payment_not_found", "Payment not found")
        existing = await _by_idempotency(db, idempotency_key)
        if existing is not None:
            return _validate_idempotent_refund(
                existing,
                payment_id=payment_id,
                request_hash=request_hash,
            )
        if payment.status != PaymentStatus.PAID:
            raise ConflictError(
                "payment_not_refundable", "Only a financially settled payment can be refunded"
            )
        if payment.provider_account_id is None:
            raise ConflictError(
                "refund_provider_binding_invalid", "Payment provider binding is invalid"
            )
        active = await _active_refund(db, payment.id)
        if active is not None:
            raise ConflictError("refund_already_active", "A refund workflow is already active")
        account = await db.get(PaymentProviderAccount, payment.provider_account_id)
        capture = await db.scalar(
            select(PaymentProviderOperation)
            .where(
                PaymentProviderOperation.payment_id == payment.id,
                PaymentProviderOperation.operation_type == PaymentProviderOperationType.CAPTURE,
            )
            .with_for_update()
        )
        capture = _validate_capture_binding(payment, capture, account)
        committed = int(
            await db.scalar(
                select(func.coalesce(func.sum(Refund.amount_minor), 0)).where(
                    Refund.payment_id == payment.id,
                    Refund.status.in_(REFUND_COMMITTED_STATUSES),
                )
            )
            or 0
        )
        amount_minor = refundable_amount(
            captured_amount_minor=capture.amount_minor,
            committed_refund_minor=committed,
        )
        validate_refund_amount(
            captured_amount_minor=capture.amount_minor,
            already_refunded_minor=committed,
            refund_amount_minor=amount_minor,
        )
        if amount_minor != capture.amount_minor:
            raise ConflictError("partial_refund_not_supported", "Partial refunds are not enabled")

        refund = Refund(
            payment_id=payment.id,
            capture_operation_id=capture.id,
            provider_account_id=payment.provider_account_id,
            requested_by_user_id=actor.id,
            amount_minor=amount_minor,
            currency=capture.currency,
            reason_code=payload.reason_code,
            reason_text=payload.reason_text,
            status=RefundStatus.APPROVED,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            approved_at=now,
        )
        db.add(refund)
        await db.flush()
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.PAID,
            new_status=PaymentStatus.REFUND_PENDING,
            db=db,
        )
        audit_data = {
            "refund_id": str(refund.id),
            "payment_id": str(payment.id),
            "company_id": str(payment.company_id),
            "amount_minor": amount_minor,
            "currency": capture.currency,
            "reason_code": payload.reason_code.value,
            "actor_user_id": str(actor.id),
            "request_id": request_id,
        }
        for event_type in ("payment_refund_requested", "payment_refund_approved"):
            add_audit(
                db,
                event_type=event_type,
                entity_type="refund",
                entity_id=refund.id,
                actor_user_id=actor.id,
                data=audit_data,
            )
        await enqueue_refund_provider_operation(
            db,
            payment=payment,
            refund=refund,
            capture=capture,
            actor_user_id=actor.id,
        )
    return refund


async def cancel_refund(
    db: AsyncSession,
    *,
    refund_id: UUID,
    actor: User,
) -> Refund:
    _require_refund_admin(actor)
    request_id = current_or_create_request_id()
    async with db.begin():
        operation = await db.scalar(
            select(PaymentProviderOperation)
            .where(PaymentProviderOperation.refund_id == refund_id)
            .with_for_update()
        )
        refund = await db.scalar(select(Refund).where(Refund.id == refund_id).with_for_update())
        if refund is None:
            raise NotFoundError("refund_not_found", "Refund not found")
        if refund.status != RefundStatus.APPROVED:
            raise ConflictError(
                "refund_cancellation_forbidden",
                "Only a pre-provider approved refund can be cancelled",
            )
        if operation is not None and (
            operation.status != PaymentProviderOperationStatus.PENDING
            or operation.attempt_count != 0
            or operation.processing_started_at is not None
            or operation.claim_token is not None
        ):
            raise ConflictError(
                "refund_cancellation_forbidden",
                "Refund provider execution has already started",
            )
        payment = await db.scalar(
            select(PaymentTransaction)
            .where(PaymentTransaction.id == refund.payment_id)
            .with_for_update()
        )
        if payment is None:
            raise ConflictError("refund_payment_missing", "Refund payment is unavailable")
        now = datetime.now(UTC)
        PaymentStateMachine.cancel_approved_refund(payment, db=db, actor_user_id=actor.id)
        refund.status = RefundStatus.CANCELLED
        refund.cancelled_at = now
        refund.updated_at = now
        if operation is not None:
            operation.status = PaymentProviderOperationStatus.CANCELLED
            operation.available_at = None
            operation.completed_at = now
            operation.reconciliation_status = PaymentReconciliationStatus.RESOLVED
            operation.next_reconciliation_at = None
            operation.last_error_code = "refund_cancelled_before_provider"
            operation.updated_at = now
        add_audit(
            db,
            event_type="payment_refund_cancelled",
            entity_type="refund",
            entity_id=refund.id,
            actor_user_id=actor.id,
            data={
                "refund_id": str(refund.id),
                "payment_id": str(payment.id),
                "company_id": str(payment.company_id),
                "amount_minor": refund.amount_minor,
                "currency": refund.currency,
                "reason_code": refund.reason_code.value,
                "actor_user_id": str(actor.id),
                "request_id": request_id,
            },
        )
    return refund


async def list_refunds(db: AsyncSession, *, payment_id: UUID) -> list[Refund]:
    payment_exists = await db.scalar(
        select(PaymentTransaction.id).where(PaymentTransaction.id == payment_id)
    )
    if payment_exists is None:
        raise NotFoundError("payment_not_found", "Payment not found")
    return list(
        (
            await db.scalars(
                select(Refund)
                .where(Refund.payment_id == payment_id)
                .order_by(Refund.created_at.desc(), Refund.id)
            )
        ).all()
    )


async def get_refund(db: AsyncSession, *, refund_id: UUID) -> Refund:
    refund = await db.get(Refund, refund_id)
    if refund is None:
        raise NotFoundError("refund_not_found", "Refund not found")
    return refund
