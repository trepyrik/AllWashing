import base64
import binascii
import hashlib
import hmac
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.core.config import Settings, get_settings
from app.core.errors import DomainError
from app.integrations.payment_provider.base import VerifiedWebhookEvent
from app.integrations.payment_provider.bepaid import BePaidPaymentProvider
from app.integrations.payment_provider.errors import (
    ProviderAuthenticationError,
    ProviderProtocolError,
)
from app.modules.audit.service import add_audit
from app.modules.payment_accounts.credentials import (
    BePaidCredentials,
    PaymentCredentialResolver,
)
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payments.models import (
    PaymentEvent,
    PaymentEventProcessingStatus,
    PaymentPurpose,
    PaymentStatus,
    PaymentTransaction,
)
from app.modules.payments.state_machine import PaymentStateMachine
from app.modules.wash_sessions.service import create_initial_session_and_command
from app.modules.wash_sessions.top_up_service import authorize_top_up_and_create_command

logger = structlog.get_logger()

SUCCESS_IDEMPOTENT_STATES = frozenset(
    {
        PaymentStatus.AUTHORIZED,
        PaymentStatus.EQUIPMENT_START_PENDING,
        PaymentStatus.EQUIPMENT_STARTED,
        PaymentStatus.CAPTURE_PENDING,
        PaymentStatus.PAID,
    }
)
AUTHORIZATION_INPUT_STATES = frozenset(
    {PaymentStatus.CUSTOMER_ACTION_REQUIRED, PaymentStatus.AUTHORIZATION_PENDING}
)


def webhook_authentication_error() -> DomainError:
    return DomainError(
        "webhook_authentication_failed",
        "Webhook authentication failed",
        status_code=401,
    )


def validate_webhook_envelope(
    *, content_type: str | None, content_length: str | None, max_body_bytes: int
) -> None:
    normalized_type = (content_type or "").lower().split(";", 1)[0].strip()
    if normalized_type != "application/json":
        raise DomainError("invalid_webhook", "Webhook request is invalid", status_code=415)
    if content_length is not None:
        try:
            declared_length = int(content_length)
        except ValueError as exc:
            raise DomainError(
                "invalid_webhook", "Webhook request is invalid", status_code=400
            ) from exc
        if declared_length < 0 or declared_length > max_body_bytes:
            raise DomainError("webhook_too_large", "Webhook request is too large", status_code=413)


def validate_webhook_body_size(raw_body: bytes, max_body_bytes: int) -> None:
    if not raw_body or len(raw_body) > max_body_bytes:
        status_code = 413 if len(raw_body) > max_body_bytes else 400
        raise DomainError("invalid_webhook", "Webhook request is invalid", status_code=status_code)


async def read_bounded_webhook_body(request: Request, max_body_bytes: int) -> bytes:
    """Read at most one byte beyond the configured limit without trusting Content-Length."""
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > max_body_bytes:
            raise DomainError("webhook_too_large", "Webhook request is too large", status_code=413)
    raw_body = bytes(body)
    validate_webhook_body_size(raw_body, max_body_bytes)
    return raw_body


def _parse_basic_authorization(value: str | None) -> tuple[str, str]:
    if value is None or len(value) > 4096:
        raise webhook_authentication_error()
    scheme, separator, encoded = value.partition(" ")
    if separator != " " or scheme.lower() != "basic" or not encoded:
        raise webhook_authentication_error()
    try:
        decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise webhook_authentication_error() from exc
    shop_id, separator, secret = decoded.partition(":")
    if separator != ":" or not shop_id or not secret:
        raise webhook_authentication_error()
    return shop_id, secret


async def _authenticate_account(
    db: AsyncSession,
    *,
    authorization: str | None,
    credential_resolver: PaymentCredentialResolver,
) -> tuple[PaymentProviderAccount, BePaidCredentials]:
    shop_id, supplied_secret = _parse_basic_authorization(authorization)
    accounts = list(
        (
            await db.scalars(
                select(PaymentProviderAccount)
                .where(
                    PaymentProviderAccount.provider == "bepaid",
                    PaymentProviderAccount.provider_mode == PaymentProviderAccountMode.SANDBOX,
                    PaymentProviderAccount.status == PaymentProviderAccountStatus.ACTIVE,
                    PaymentProviderAccount.external_merchant_id == shop_id,
                )
                .limit(2)
            )
        ).all()
    )
    if len(accounts) != 1:
        raise webhook_authentication_error()
    account = accounts[0]
    try:
        resolved = await credential_resolver.resolve(account.credential_reference)
    except DomainError as exc:
        raise DomainError(
            "webhook_temporarily_unavailable",
            "Webhook processing is temporarily unavailable",
            status_code=503,
        ) from exc
    if not isinstance(resolved, BePaidCredentials):
        raise DomainError(
            "webhook_temporarily_unavailable",
            "Webhook processing is temporarily unavailable",
            status_code=503,
        )
    expected_secret = resolved.secret_key.get_secret_value()
    if not (
        hmac.compare_digest(shop_id, resolved.shop_id)
        and hmac.compare_digest(supplied_secret, expected_secret)
    ):
        raise webhook_authentication_error()
    return account, resolved


def _sanitized_payload(verified: VerifiedWebhookEvent, raw_body: bytes) -> dict[str, Any]:
    return {
        "raw_body_sha256": hashlib.sha256(raw_body).hexdigest(),
        "transaction": {
            "uid": verified.provider_transaction_id,
            "type": verified.event_type.split(".", 1)[0],
            "status": verified.provider_status,
            "tracking_id": verified.tracking_id,
            "amount": verified.amount_minor,
            "currency": verified.currency,
            "test": verified.test,
        },
    }


async def _existing_event(db: AsyncSession, provider_event_id: str) -> PaymentEvent | None:
    return cast(
        PaymentEvent | None,
        await db.scalar(
            select(PaymentEvent).where(
                PaymentEvent.provider == "bepaid",
                PaymentEvent.provider_event_id == provider_event_id,
            )
        ),
    )


async def _manual_review(
    db: AsyncSession,
    payment: PaymentTransaction,
    event: PaymentEvent,
    reason: str,
) -> None:
    if payment.status != PaymentStatus.MANUAL_REVIEW:
        PaymentStateMachine.transition(
            payment,
            expected_status=payment.status,
            new_status=PaymentStatus.MANUAL_REVIEW,
            db=db,
            failure_code=reason,
            failure_message="Provider confirmation requires support review",
        )
    event.processing_status = PaymentEventProcessingStatus.REJECTED
    event.processing_error = reason
    add_audit(
        db,
        event_type="payment_webhook_manual_review",
        entity_type="payment_event",
        entity_id=event.id,
        data={"reason": reason, "payment_id": str(payment.id), "provider": "bepaid"},
    )
    from app.modules.wash_sessions.top_up_service import synchronize_top_up_with_payment

    await synchronize_top_up_with_payment(db, payment)


async def _process_verified_event(
    db: AsyncSession,
    *,
    account: PaymentProviderAccount,
    verified: VerifiedWebhookEvent,
    raw_body: bytes,
) -> None:
    event = PaymentEvent(
        provider="bepaid",
        provider_event_id=verified.provider_event_id,
        provider_payment_id=verified.provider_payment_id,
        event_type=verified.event_type,
        signature_valid=True,
        raw_payload=_sanitized_payload(verified, raw_body),
    )
    db.add(event)
    await db.flush()
    add_audit(
        db,
        event_type="payment_webhook_verified",
        entity_type="payment_event",
        entity_id=event.id,
        data={"provider": "bepaid", "provider_event_id": verified.provider_event_id},
    )

    transaction_type = verified.event_type.split(".", 1)[0]
    if transaction_type != "authorization":
        event.processing_status = PaymentEventProcessingStatus.REJECTED
        event.processing_error = "unsupported_webhook_event"
        event.processed_at = datetime.now(UTC)
        return

    try:
        payment_id = UUID(verified.tracking_id or "")
    except ValueError:
        event.processing_status = PaymentEventProcessingStatus.REJECTED
        event.processing_error = "payment_not_found"
        event.processed_at = datetime.now(UTC)
        return

    payment = await db.scalar(
        select(PaymentTransaction).where(PaymentTransaction.id == payment_id).with_for_update()
    )
    if payment is None:
        event.processing_status = PaymentEventProcessingStatus.REJECTED
        event.processing_error = "payment_not_found"
        event.processed_at = datetime.now(UTC)
        return
    event.payment_id = payment.id

    mismatch: str | None = None
    if payment.provider_account_id != account.id:
        mismatch = "webhook_account_mismatch"
    elif payment.provider != "bepaid":
        mismatch = "webhook_provider_mismatch"
    elif verified.amount_minor != payment.card_amount_minor:
        mismatch = "webhook_amount_mismatch"
    elif verified.currency != payment.currency:
        mismatch = "webhook_currency_mismatch"
    elif verified.test is not True:
        mismatch = "webhook_environment_mismatch"
    elif (
        payment.provider_transaction_id is not None
        and payment.provider_transaction_id != verified.provider_transaction_id
    ):
        mismatch = "webhook_transaction_conflict"
    if mismatch is not None:
        await _manual_review(db, payment, event, mismatch)
        event.processed_at = datetime.now(UTC)
        return

    status = verified.provider_status
    if status not in {"successful", "failed", "incomplete"}:
        event.processing_status = PaymentEventProcessingStatus.REJECTED
        event.processing_error = "unsupported_provider_status"
        event.processed_at = datetime.now(UTC)
        return
    if payment.provider_transaction_id is None:
        payment.provider_transaction_id = verified.provider_transaction_id

    if status == "successful":
        if payment.status in AUTHORIZATION_INPUT_STATES:
            PaymentStateMachine.transition(
                payment,
                expected_status=payment.status,
                new_status=PaymentStatus.AUTHORIZED,
                db=db,
            )
            if payment.purpose == PaymentPurpose.SESSION_TOP_UP:
                await authorize_top_up_and_create_command(db, payment)
            else:
                await create_initial_session_and_command(db, payment)
            add_audit(
                db,
                event_type="payment_authorization_confirmed",
                entity_type="payment",
                entity_id=payment.id,
                actor_user_id=payment.user_id,
                data={"provider": "bepaid", "provider_event_id": verified.provider_event_id},
            )
        elif payment.status == PaymentStatus.AUTHORIZED:
            if payment.purpose == PaymentPurpose.SESSION_TOP_UP:
                await authorize_top_up_and_create_command(db, payment)
            else:
                await create_initial_session_and_command(db, payment)
        elif payment.status not in SUCCESS_IDEMPOTENT_STATES:
            await _manual_review(db, payment, event, "provider_state_conflict")
            event.processed_at = datetime.now(UTC)
            return
    elif status == "failed":
        if payment.status in AUTHORIZATION_INPUT_STATES:
            PaymentStateMachine.transition(
                payment,
                expected_status=payment.status,
                new_status=PaymentStatus.FAILED,
                db=db,
                failure_code="authorization_failed",
                failure_message="Payment authorization failed",
            )
            from app.modules.wash_sessions.top_up_service import synchronize_top_up_with_payment

            await synchronize_top_up_with_payment(db, payment)
        elif payment.status != PaymentStatus.FAILED:
            await _manual_review(db, payment, event, "provider_state_conflict")
            event.processed_at = datetime.now(UTC)
            return
    event.processing_status = PaymentEventProcessingStatus.PROCESSED
    event.processed_at = datetime.now(UTC)


async def process_bepaid_webhook(
    db: AsyncSession,
    *,
    raw_body: bytes,
    authorization: str | None,
    content_signature: str | None,
    credential_resolver: PaymentCredentialResolver,
    settings: Settings | None = None,
) -> dict[str, str | bool]:
    config = settings or get_settings()
    try:
        async with db.begin():
            account, credentials = await _authenticate_account(
                db,
                authorization=authorization,
                credential_resolver=credential_resolver,
            )
            provider = BePaidPaymentProvider(
                account=account,
                credentials=credentials,
                settings=config,
            )
            try:
                verified = provider.verify_and_parse_webhook(raw_body, content_signature or "")
            except ProviderAuthenticationError as exc:
                raise webhook_authentication_error() from exc
            except ProviderProtocolError as exc:
                raise DomainError(
                    "invalid_webhook",
                    "Webhook request is invalid",
                    status_code=422,
                ) from exc
            if await _existing_event(db, verified.provider_event_id):
                return {"status": "accepted", "duplicate": True}
            await _process_verified_event(
                db,
                account=account,
                verified=verified,
                raw_body=raw_body,
            )
            logger.info(
                "payment_webhook_verified",
                provider="bepaid",
                provider_account_id=str(account.id),
                provider_payment_id=verified.provider_payment_id,
                provider_event_id=verified.provider_event_id,
                event_type=verified.event_type,
                signature_valid=True,
            )
    except IntegrityError:
        await db.rollback()
        if await _existing_event(db, verified.provider_event_id):
            return {"status": "accepted", "duplicate": True}
        raise
    return {"status": "accepted", "duplicate": False}
