from sqlalchemy.ext.asyncio import AsyncSession

from app.core.correlation import current_or_create_request_id
from app.core.errors import ConflictError
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.errors import ProviderError
from app.modules.audit.service import add_audit
from app.modules.payments.invariants import validate_refund_amount
from app.modules.payments.models import (
    PaymentStatus,
    PaymentTransaction,
    Refund,
    RefundStatus,
)
from app.modules.payments.state_machine import PaymentStateMachine


async def refund_payment(
    db: AsyncSession,
    *,
    payment: PaymentTransaction,
    amount_minor: int,
    reason: str,
    idempotency_key: str,
    provider: PaymentProvider,
) -> Refund:
    validate_refund_amount(
        captured_amount_minor=payment.amount_minor,
        already_refunded_minor=0,
        refund_amount_minor=amount_minor,
    )
    if amount_minor != payment.amount_minor:
        raise ConflictError(
            "partial_refund_not_supported", "Partial refunds are not enabled in this sprint"
        )
    refund = Refund(
        payment_id=payment.id,
        amount_minor=amount_minor,
        reason=reason,
        status=RefundStatus.PENDING,
        idempotency_key=idempotency_key,
    )
    db.add(refund)
    await db.flush()
    PaymentStateMachine.transition(
        payment,
        expected_status=PaymentStatus.PAID,
        new_status=PaymentStatus.REFUND_PENDING,
        db=db,
    )
    add_audit(
        db,
        event_type="refund_created",
        entity_type="refund",
        entity_id=refund.id,
        actor_user_id=payment.user_id,
        data={"payment_id": str(payment.id), "amount_minor": amount_minor},
    )
    request_id = current_or_create_request_id()
    try:
        result = await provider.refund(
            provider_payment_id=payment.provider_payment_id or "",
            amount_minor=payment.card_amount_minor,
            request_id=request_id,
        )
    except ProviderError as exc:
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.REFUND_PENDING,
            new_status=PaymentStatus.MANUAL_REVIEW,
            db=db,
            failure_code=("provider_state_ambiguous" if exc.ambiguous else exc.code),
            failure_message="Refund requires support review",
        )
        return refund
    if not result.success:
        refund.status = RefundStatus.FAILED
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.REFUND_PENDING,
            new_status=PaymentStatus.MANUAL_REVIEW,
            db=db,
            failure_code="refund_failed",
            failure_message="Refund requires support review",
        )
        return refund
    refund.status = RefundStatus.SUCCEEDED
    refund.provider_refund_id = result.provider_refund_id
    PaymentStateMachine.transition(
        payment,
        expected_status=PaymentStatus.REFUND_PENDING,
        new_status=PaymentStatus.REFUNDED,
        db=db,
    )
    return refund
