from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.modules.audit.service import add_audit
from app.modules.payments.models import (
    PaymentProviderOperationType,
    PaymentPurpose,
    PaymentStatus,
    PaymentTransaction,
)

SETTLEMENT_REPAIRABLE_REVIEW_CODES = frozenset(
    {"settlement_outcome_unknown", "settlement_reconciliation_exhausted"}
)

ALLOWED_TRANSITIONS: dict[PaymentStatus, set[PaymentStatus]] = {
    PaymentStatus.CREATED: {PaymentStatus.CHECKOUT_PENDING},
    PaymentStatus.CHECKOUT_PENDING: {
        PaymentStatus.CUSTOMER_ACTION_REQUIRED,
        PaymentStatus.AUTHORIZATION_PENDING,
        PaymentStatus.FAILED,
    },
    PaymentStatus.CUSTOMER_ACTION_REQUIRED: {
        PaymentStatus.AUTHORIZATION_PENDING,
        PaymentStatus.AUTHORIZED,
        PaymentStatus.FAILED,
    },
    PaymentStatus.AUTHORIZATION_PENDING: {PaymentStatus.AUTHORIZED, PaymentStatus.FAILED},
    PaymentStatus.AUTHORIZED: {
        PaymentStatus.EQUIPMENT_START_PENDING,
        PaymentStatus.CANCEL_PENDING,
    },
    PaymentStatus.EQUIPMENT_START_PENDING: {
        PaymentStatus.EQUIPMENT_STARTED,
        PaymentStatus.CANCEL_PENDING,
    },
    PaymentStatus.EQUIPMENT_STARTED: {PaymentStatus.CAPTURE_PENDING},
    PaymentStatus.CAPTURE_PENDING: {PaymentStatus.PAID, PaymentStatus.MANUAL_REVIEW},
    PaymentStatus.PAID: {PaymentStatus.REFUND_PENDING},
    PaymentStatus.CANCEL_PENDING: {PaymentStatus.CANCELLED, PaymentStatus.MANUAL_REVIEW},
    PaymentStatus.REFUND_PENDING: {
        PaymentStatus.PARTIALLY_REFUNDED,
        PaymentStatus.REFUNDED,
        PaymentStatus.MANUAL_REVIEW,
    },
}

MANUAL_REVIEW_FROM = {
    PaymentStatus.CHECKOUT_PENDING,
    PaymentStatus.CUSTOMER_ACTION_REQUIRED,
    PaymentStatus.AUTHORIZATION_PENDING,
    PaymentStatus.AUTHORIZED,
    PaymentStatus.EQUIPMENT_START_PENDING,
    PaymentStatus.EQUIPMENT_STARTED,
    PaymentStatus.CAPTURE_PENDING,
    PaymentStatus.CANCEL_PENDING,
    PaymentStatus.PAID,
    PaymentStatus.FAILED,
    PaymentStatus.CANCELLED,
    PaymentStatus.REFUNDED,
}


class PaymentStateMachine:
    @staticmethod
    def transition(
        payment: PaymentTransaction,
        *,
        expected_status: PaymentStatus,
        new_status: PaymentStatus,
        db: AsyncSession | None = None,
        failure_code: str | None = None,
        failure_message: str | None = None,
    ) -> None:
        if payment.status != expected_status:
            raise ConflictError(
                "payment_state_conflict",
                f"Expected payment status {expected_status.value}",
            )
        allowed = ALLOWED_TRANSITIONS.get(expected_status, set())
        if (
            expected_status == PaymentStatus.AUTHORIZED
            and new_status == PaymentStatus.CAPTURE_PENDING
            and payment.purpose == PaymentPurpose.SUBSCRIPTION_PURCHASE
        ):
            allowed = allowed | {PaymentStatus.CAPTURE_PENDING}
        if new_status == PaymentStatus.MANUAL_REVIEW and expected_status in MANUAL_REVIEW_FROM:
            allowed = allowed | {PaymentStatus.MANUAL_REVIEW}
        if new_status not in allowed:
            raise ConflictError(
                "invalid_payment_transition",
                f"Transition {expected_status.value} -> {new_status.value} is not allowed",
            )
        now = datetime.now(UTC)
        payment.status = new_status
        payment.updated_at = now
        payment.failure_code = failure_code
        payment.failure_message = failure_message
        if new_status == PaymentStatus.AUTHORIZED:
            payment.authorized_at = now
        elif new_status == PaymentStatus.PAID:
            payment.captured_at = now
        elif new_status == PaymentStatus.CANCELLED:
            payment.cancelled_at = now
        elif new_status == PaymentStatus.FAILED:
            payment.failed_at = now
        if db is not None:
            add_audit(
                db,
                event_type=(
                    "payment_manual_review"
                    if new_status == PaymentStatus.MANUAL_REVIEW
                    else "payment_state_changed"
                ),
                entity_type="payment",
                entity_id=payment.id,
                actor_user_id=payment.user_id,
                data={"from": expected_status.value, "to": new_status.value},
            )

    @staticmethod
    def reconcile_settlement_success(
        payment: PaymentTransaction,
        *,
        operation_type: PaymentProviderOperationType,
        db: AsyncSession,
    ) -> bool:
        """Apply only a proven settlement result, including narrowly guarded repair."""
        expected, target = {
            PaymentProviderOperationType.CAPTURE: (
                PaymentStatus.CAPTURE_PENDING,
                PaymentStatus.PAID,
            ),
            PaymentProviderOperationType.VOID: (
                PaymentStatus.CANCEL_PENDING,
                PaymentStatus.CANCELLED,
            ),
            PaymentProviderOperationType.REFUND: (
                PaymentStatus.REFUND_PENDING,
                PaymentStatus.REFUNDED,
            ),
        }[operation_type]
        if payment.status == target:
            return False
        if payment.status == expected:
            PaymentStateMachine.transition(
                payment,
                expected_status=expected,
                new_status=target,
                db=db,
            )
            return True
        if (
            payment.status != PaymentStatus.MANUAL_REVIEW
            or payment.failure_code not in SETTLEMENT_REPAIRABLE_REVIEW_CODES
        ):
            raise ConflictError(
                "payment_reconciliation_repair_forbidden",
                "Manual review was not caused by unresolved settlement",
            )

        now = datetime.now(UTC)
        payment.status = target
        payment.updated_at = now
        payment.failure_code = None
        payment.failure_message = None
        if target == PaymentStatus.PAID:
            payment.captured_at = now
        else:
            payment.cancelled_at = now
        add_audit(
            db,
            event_type="payment_reconciliation_repaired",
            entity_type="payment",
            entity_id=payment.id,
            actor_user_id=payment.user_id,
            data={"from": PaymentStatus.MANUAL_REVIEW.value, "to": target.value},
        )
        return True

    @staticmethod
    def cancel_approved_refund(
        payment: PaymentTransaction,
        *,
        db: AsyncSession,
        actor_user_id: UUID,
    ) -> None:
        """Restore PAID only while a refund is still pre-provider and cancellable."""
        if payment.status != PaymentStatus.REFUND_PENDING:
            raise ConflictError(
                "refund_payment_state_conflict",
                "Payment is not awaiting refund execution",
            )
        now = datetime.now(UTC)
        payment.status = PaymentStatus.PAID
        payment.updated_at = now
        payment.failure_code = None
        payment.failure_message = None
        add_audit(
            db,
            event_type="payment_refund_payment_restored",
            entity_type="payment",
            entity_id=payment.id,
            actor_user_id=actor_user_id,
            data={"from": PaymentStatus.REFUND_PENDING.value, "to": PaymentStatus.PAID.value},
        )
