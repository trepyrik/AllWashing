import json
from datetime import UTC, datetime
from typing import Any, cast

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import DomainError
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.sensitive_data import sanitize_payment_data_for_storage
from app.modules.audit.service import add_audit
from app.modules.payment_accounts.models import PaymentProviderAccount
from app.modules.payment_accounts.resolver import validate_webhook_merchant_identity
from app.modules.payments.models import (
    PaymentEvent,
    PaymentEventProcessingStatus,
    PaymentStatus,
    PaymentTransaction,
)
from app.modules.payments.state_machine import PaymentStateMachine

logger = structlog.get_logger()


def _untrusted_metadata(raw_body: bytes) -> tuple[dict[str, Any], str, str, str]:
    try:
        payload = json.loads(raw_body)
        if not isinstance(payload, dict):
            raise ValueError
        return (
            payload,
            str(payload.get("event_id", "unknown")),
            str(payload.get("provider_payment_id", "unknown")),
            str(payload.get("event_type", "unknown")),
        )
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise DomainError("invalid_webhook", "Malformed webhook payload", status_code=422) from exc


async def _existing_event(
    db: AsyncSession, provider: str, provider_event_id: str
) -> PaymentEvent | None:
    return cast(
        PaymentEvent | None,
        await db.scalar(
            select(PaymentEvent).where(
                PaymentEvent.provider == provider,
                PaymentEvent.provider_event_id == provider_event_id,
            )
        ),
    )


async def process_webhook(
    db: AsyncSession,
    *,
    provider: PaymentProvider,
    raw_body: bytes,
    signature: str,
) -> dict[str, str | bool]:
    raw_payload, event_id, provider_payment_id, event_type = _untrusted_metadata(raw_body)
    verification_error: DomainError | None = None
    try:
        verified = provider.verify_and_parse_webhook(raw_body, signature)
    except DomainError as exc:
        verified = None
        verification_error = exc

    if verified is not None:
        event_id = verified.provider_event_id
        provider_payment_id = verified.provider_payment_id
        event_type = verified.event_type

    stored_payload = cast(dict[str, Any], sanitize_payment_data_for_storage(raw_payload))

    try:
        async with db.begin():
            if await _existing_event(db, provider.name, event_id):
                return {"status": "accepted", "duplicate": True}
            event = PaymentEvent(
                provider=provider.name,
                provider_event_id=event_id,
                provider_payment_id=provider_payment_id,
                event_type=event_type,
                signature_valid=verified is not None,
                raw_payload=stored_payload,
            )
            db.add(event)
            await db.flush()
            logger.info(
                "payment_webhook_received",
                provider=provider.name,
                provider_event_id=event_id,
                provider_payment_id=provider_payment_id,
                signature_valid=verified is not None,
            )
            add_audit(
                db,
                event_type="webhook_received",
                entity_type="payment_event",
                entity_id=event.id,
                data={"provider_event_id": event_id, "provider": provider.name},
            )
            if verification_error:
                event.processing_status = PaymentEventProcessingStatus.REJECTED
                event.processing_error = verification_error.code
                event.processed_at = datetime.now(UTC)
                add_audit(
                    db,
                    event_type="webhook_rejected",
                    entity_type="payment_event",
                    entity_id=event.id,
                    data={"reason": verification_error.code},
                )
            else:
                assert verified is not None
                payment = await db.scalar(
                    select(PaymentTransaction)
                    .where(PaymentTransaction.provider_payment_id == verified.provider_payment_id)
                    .with_for_update()
                )
                if payment is None:
                    event.processing_status = PaymentEventProcessingStatus.REJECTED
                    event.processing_error = "payment_not_found"
                    event.processed_at = datetime.now(UTC)
                else:
                    event.payment_id = payment.id
                    mismatch = None
                    if verified.amount_minor != payment.card_amount_minor:
                        mismatch = "webhook_amount_mismatch"
                    elif verified.currency != payment.currency:
                        mismatch = "webhook_currency_mismatch"
                    elif payment.provider != provider.name:
                        mismatch = "webhook_provider_mismatch"
                    elif verified.provider_account_id is not None:
                        account = (
                            await db.get(PaymentProviderAccount, payment.provider_account_id)
                            if payment.provider_account_id is not None
                            else None
                        )
                        if account is None or not validate_webhook_merchant_identity(
                            account, verified.provider_account_id
                        ):
                            mismatch = "webhook_account_mismatch"
                    if mismatch:
                        PaymentStateMachine.transition(
                            payment,
                            expected_status=payment.status,
                            new_status=PaymentStatus.MANUAL_REVIEW,
                            db=db,
                            failure_code=mismatch,
                            failure_message="Provider confirmation requires support review",
                        )
                        event.processing_status = PaymentEventProcessingStatus.REJECTED
                        event.processing_error = mismatch
                        add_audit(
                            db,
                            event_type="webhook_rejected",
                            entity_type="payment_event",
                            entity_id=event.id,
                            data={"reason": mismatch, "payment_id": str(payment.id)},
                        )
                        logger.warning(
                            "payment_webhook_rejected",
                            payment_id=str(payment.id),
                            provider_event_id=event_id,
                            reason=mismatch,
                        )
                    elif payment.status != PaymentStatus.AUTHORIZATION_PENDING:
                        PaymentStateMachine.transition(
                            payment,
                            expected_status=payment.status,
                            new_status=PaymentStatus.MANUAL_REVIEW,
                            db=db,
                            failure_code="provider_state_conflict",
                            failure_message="Provider state requires support review",
                        )
                        event.processing_status = PaymentEventProcessingStatus.REJECTED
                        event.processing_error = "provider_state_conflict"
                        add_audit(
                            db,
                            event_type="webhook_rejected",
                            entity_type="payment_event",
                            entity_id=event.id,
                            data={
                                "reason": "provider_state_conflict",
                                "payment_id": str(payment.id),
                            },
                        )
                    elif verified.event_type == "authorization.succeeded":
                        if verified.provider_transaction_id is None:
                            PaymentStateMachine.transition(
                                payment,
                                expected_status=PaymentStatus.AUTHORIZATION_PENDING,
                                new_status=PaymentStatus.MANUAL_REVIEW,
                                db=db,
                                failure_code="authorization_uid_missing",
                                failure_message="Provider confirmation requires support review",
                            )
                            event.processing_status = PaymentEventProcessingStatus.REJECTED
                            event.processing_error = "authorization_uid_missing"
                        else:
                            payment.provider_transaction_id = verified.provider_transaction_id
                            PaymentStateMachine.transition(
                                payment,
                                expected_status=PaymentStatus.AUTHORIZATION_PENDING,
                                new_status=PaymentStatus.AUTHORIZED,
                                db=db,
                            )
                            from app.modules.payments.models import PaymentPurpose

                            if payment.purpose == PaymentPurpose.SESSION_TOP_UP:
                                from app.modules.wash_sessions.top_up_service import (
                                    authorize_top_up_and_create_command,
                                )

                                await authorize_top_up_and_create_command(db, payment)
                            else:
                                from app.modules.wash_sessions.service import (
                                    create_initial_session_and_command,
                                )

                                await create_initial_session_and_command(db, payment)
                            event.processing_status = PaymentEventProcessingStatus.PROCESSED
                    elif verified.event_type == "authorization.failed":
                        PaymentStateMachine.transition(
                            payment,
                            expected_status=PaymentStatus.AUTHORIZATION_PENDING,
                            new_status=PaymentStatus.FAILED,
                            db=db,
                            failure_code="authorization_failed",
                            failure_message="Payment authorization failed",
                        )
                        event.processing_status = PaymentEventProcessingStatus.PROCESSED
                    else:
                        event.processing_status = PaymentEventProcessingStatus.REJECTED
                        event.processing_error = "unsupported_webhook_event"
                        add_audit(
                            db,
                            event_type="webhook_rejected",
                            entity_type="payment_event",
                            entity_id=event.id,
                            data={"reason": "unsupported_webhook_event"},
                        )
                    from app.modules.wash_sessions.top_up_service import (
                        synchronize_top_up_with_payment,
                    )

                    await synchronize_top_up_with_payment(db, payment)
                    event.processed_at = datetime.now(UTC)
    except IntegrityError:
        await db.rollback()
        if await _existing_event(db, provider.name, event_id):
            return {"status": "accepted", "duplicate": True}
        raise

    if verification_error:
        raise verification_error
    return {"status": "accepted", "duplicate": False}
