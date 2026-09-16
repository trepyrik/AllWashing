import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.correlation import current_or_create_request_id
from app.core.errors import ConflictError, ForbiddenError
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.errors import ProviderError, to_safe_domain_error
from app.integrations.payment_provider.factory import get_payment_provider_for_account
from app.modules.audit.service import add_audit
from app.modules.car_washes.models import StationStatus
from app.modules.equipment.models import (
    EquipmentCommand,
    EquipmentCommandStatus,
    EquipmentCommandType,
)
from app.modules.payment_accounts.credentials import (
    PaymentCredentialResolver,
    get_payment_credential_resolver,
)
from app.modules.payment_accounts.errors import PaymentAccountEnvironmentMismatch
from app.modules.payment_accounts.resolver import PaymentAccountResolver
from app.modules.payments.models import (
    PaymentProviderOperationType,
    PaymentPurpose,
    PaymentStatus,
    PaymentTransaction,
)
from app.modules.payments.provider_operations import enqueue_provider_operation
from app.modules.payments.state_machine import PaymentStateMachine
from app.modules.users.models import User
from app.modules.wash_sessions.models import (
    WashSession,
    WashSessionStatus,
    WashSessionTopUp,
    WashSessionTopUpStatus,
)
from app.modules.wash_sessions.schemas import (
    TopUpOptionsResponse,
    WashSessionTopUpCreate,
    WashSessionTopUpResponse,
)

ELIGIBLE_SESSION_STATUSES = frozenset(
    {WashSessionStatus.STARTED, WashSessionStatus.ACTIVE, WashSessionStatus.PAUSED}
)
ACTIVE_TOP_UP_STATUSES = frozenset(
    {
        WashSessionTopUpStatus.CREATED,
        WashSessionTopUpStatus.PAYMENT_PENDING,
        WashSessionTopUpStatus.CUSTOMER_ACTION_REQUIRED,
        WashSessionTopUpStatus.AUTHORIZED,
        WashSessionTopUpStatus.CREDIT_PENDING,
        WashSessionTopUpStatus.CREDIT_APPLIED,
        WashSessionTopUpStatus.CAPTURE_PENDING,
        WashSessionTopUpStatus.CANCEL_PENDING,
        WashSessionTopUpStatus.MANUAL_REVIEW,
    }
)


def _request_hash(session_id: UUID, payload: WashSessionTopUpCreate) -> str:
    canonical = f"{session_id}:{payload.amount_minor}:BYN"
    return hashlib.sha256(canonical.encode()).hexdigest()


def to_top_up_response(
    top_up: WashSessionTopUp, payment: PaymentTransaction
) -> WashSessionTopUpResponse:
    return WashSessionTopUpResponse(
        id=top_up.id,
        payment_id=payment.id,
        status=top_up.status.value,
        amount_minor=top_up.amount_minor,
        currency=top_up.currency,
        checkout_url=payment.checkout_url,
        expires_at=payment.checkout_expires_at,
    )


async def _owned_session(
    db: AsyncSession, session_id: UUID, user: User, *, lock: bool
) -> WashSession:
    statement = select(WashSession).where(
        WashSession.id == session_id, WashSession.user_id == user.id
    )
    if lock:
        statement = statement.with_for_update()
    session = await db.scalar(statement)
    if session is None:
        raise ForbiddenError("wash_session_unavailable", "Wash session is unavailable")
    return session


def _validate_eligibility(session: WashSession) -> None:
    if session.status not in ELIGIBLE_SESSION_STATUSES:
        raise ConflictError(
            "wash_session_not_top_up_eligible", "Wash session cannot receive credit"
        )
    if session.station.status != StationStatus.BUSY or not session.station.supports_add_credit:
        raise ConflictError(
            "station_top_up_unavailable", "Station cannot receive additional credit"
        )


async def get_top_up_options(
    db: AsyncSession, *, session_id: UUID, user: User
) -> TopUpOptionsResponse:
    session = await _owned_session(db, session_id, user, lock=False)
    await db.refresh(session, ["station"])
    _validate_eligibility(session)
    return TopUpOptionsResponse(
        currency="BYN", amounts_minor=list(get_settings().top_up_amounts_minor)
    )


async def create_top_up(
    db: AsyncSession,
    *,
    session_id: UUID,
    user: User,
    payload: WashSessionTopUpCreate,
    idempotency_key: str,
    provider: PaymentProvider | None = None,
    credential_resolver: PaymentCredentialResolver | None = None,
    account_resolver: PaymentAccountResolver | None = None,
) -> WashSessionTopUpResponse:
    request_hash = _request_hash(session_id, payload)
    provider_error: ProviderError | None = None
    async with db.begin():
        session = await _owned_session(db, session_id, user, lock=True)
        await db.refresh(session, ["station", "payment"])
        existing = await db.scalar(
            select(WashSessionTopUp).where(
                WashSessionTopUp.wash_session_id == session.id,
                WashSessionTopUp.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            if existing.request_hash != request_hash:
                raise ConflictError(
                    "idempotency_key_reused", "Idempotency-Key was used with another payload"
                )
            existing_payment = await db.get(PaymentTransaction, existing.payment_id)
            assert existing_payment is not None
            return to_top_up_response(existing, existing_payment)
        active = await db.scalar(
            select(WashSessionTopUp.id).where(
                WashSessionTopUp.wash_session_id == session.id,
                WashSessionTopUp.status.in_(ACTIVE_TOP_UP_STATUSES),
            )
        )
        if active is not None:
            raise ConflictError(
                "wash_session_top_up_in_progress",
                "Another top-up for this wash session is unresolved",
            )
        _validate_eligibility(session)
        if payload.amount_minor not in get_settings().top_up_amounts_minor:
            raise ConflictError("top_up_amount_not_allowed", "Top-up amount is not allowed")
        original_payment = session.payment
        resolver = account_resolver or PaymentAccountResolver(db)
        account = await resolver.resolve_for_station(
            session.station_id, expected_company_id=original_payment.company_id, lock=True
        )
        credentials = credential_resolver or get_payment_credential_resolver()
        if provider is None:
            selected_provider = await get_payment_provider_for_account(account, credentials)
        else:
            if provider.name != account.provider:
                raise PaymentAccountEnvironmentMismatch()
            await credentials.resolve(account.credential_reference)
            selected_provider = provider
        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=get_settings().payment_checkout_ttl_seconds)
        payment = PaymentTransaction(
            user_id=user.id,
            company_id=original_payment.company_id,
            car_wash_id=original_payment.car_wash_id,
            station_id=session.station_id,
            reservation_id=None,
            wash_session_id=session.id,
            purpose=PaymentPurpose.SESSION_TOP_UP,
            tariff_version_id=session.tariff_version_id,
            provider=account.provider,
            provider_account_id=account.id,
            provider_merchant_id=account.external_merchant_id,
            amount_minor=payload.amount_minor,
            bonus_amount_minor=0,
            card_amount_minor=payload.amount_minor,
            currency="BYN",
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            payment_method="card",
            save_card=False,
            checkout_expires_at=expires_at,
        )
        db.add(payment)
        await db.flush()
        top_up = WashSessionTopUp(
            wash_session_id=session.id,
            payment_id=payment.id,
            user_id=user.id,
            station_id=session.station_id,
            amount_minor=payload.amount_minor,
            currency="BYN",
            status=WashSessionTopUpStatus.PAYMENT_PENDING,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )
        db.add(top_up)
        await db.flush()
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.CREATED,
            new_status=PaymentStatus.CHECKOUT_PENDING,
            db=db,
        )
        try:
            authorization = await selected_provider.create_authorization(
                payment_id=str(payment.id),
                amount_minor=payment.card_amount_minor,
                currency=payment.currency,
                request_id=current_or_create_request_id(),
                expires_at=expires_at,
            )
        except ProviderError as exc:
            provider_error = exc
            review = exc.ambiguous
            PaymentStateMachine.transition(
                payment,
                expected_status=PaymentStatus.CHECKOUT_PENDING,
                new_status=PaymentStatus.MANUAL_REVIEW if review else PaymentStatus.FAILED,
                db=db,
                failure_code="provider_state_ambiguous" if review else exc.code,
                failure_message="Top-up requires support review" if review else exc.public_message,
            )
            top_up.status = (
                WashSessionTopUpStatus.MANUAL_REVIEW if review else WashSessionTopUpStatus.FAILED
            )
        else:
            payment.provider_payment_id = authorization.provider_payment_id
            payment.checkout_url = authorization.checkout_url
            next_payment = (
                PaymentStatus.CUSTOMER_ACTION_REQUIRED
                if authorization.customer_action_required
                else PaymentStatus.AUTHORIZATION_PENDING
            )
            PaymentStateMachine.transition(
                payment,
                expected_status=PaymentStatus.CHECKOUT_PENDING,
                new_status=next_payment,
                db=db,
            )
            top_up.status = WashSessionTopUpStatus.CUSTOMER_ACTION_REQUIRED
        add_audit(
            db,
            event_type="WASH_TOPUP_CREATED",
            entity_type="wash_session_top_up",
            entity_id=top_up.id,
            actor_user_id=user.id,
            data={
                "top_up_id": str(top_up.id),
                "payment_id": str(payment.id),
                "wash_session_id": str(session.id),
                "station_id": str(session.station_id),
                "amount_minor": top_up.amount_minor,
                "currency": top_up.currency,
            },
        )
    if provider_error is not None:
        raise to_safe_domain_error(provider_error)
    return to_top_up_response(top_up, payment)


async def get_top_up(
    db: AsyncSession, *, session_id: UUID, top_up_id: UUID, user: User
) -> WashSessionTopUpResponse:
    top_up = await db.scalar(
        select(WashSessionTopUp).where(
            WashSessionTopUp.id == top_up_id,
            WashSessionTopUp.wash_session_id == session_id,
            WashSessionTopUp.user_id == user.id,
        )
    )
    if top_up is None:
        raise ForbiddenError(
            "wash_session_top_up_unavailable", "Wash-session top-up is unavailable"
        )
    payment = await db.get(PaymentTransaction, top_up.payment_id)
    assert payment is not None
    return to_top_up_response(top_up, payment)


async def authorize_top_up_and_create_command(
    db: AsyncSession, payment: PaymentTransaction
) -> tuple[WashSessionTopUp, EquipmentCommand | None]:
    top_up = await db.scalar(
        select(WashSessionTopUp).where(WashSessionTopUp.payment_id == payment.id).with_for_update()
    )
    if top_up is None:
        raise ConflictError("top_up_binding_missing", "Top-up binding is unavailable")
    if top_up.equipment_command_id is not None:
        command = await db.get(EquipmentCommand, top_up.equipment_command_id)
        return top_up, command
    session = await db.scalar(
        select(WashSession).where(WashSession.id == top_up.wash_session_id).with_for_update()
    )
    if session is None:
        raise ConflictError("top_up_session_missing", "Top-up session is unavailable")
    await db.refresh(session, ["station"])
    now = datetime.now(UTC)
    top_up.status = WashSessionTopUpStatus.AUTHORIZED
    top_up.authorized_at = now
    add_audit(
        db,
        event_type="WASH_TOPUP_AUTHORIZED",
        entity_type="wash_session_top_up",
        entity_id=top_up.id,
        actor_user_id=payment.user_id,
        data=_audit_data(top_up),
    )
    try:
        _validate_eligibility(session)
    except ConflictError:
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.AUTHORIZED,
            new_status=PaymentStatus.CANCEL_PENDING,
            db=db,
            failure_code="top_up_session_ended_before_credit",
            failure_message="Top-up authorization will be voided",
        )
        top_up.status = WashSessionTopUpStatus.CANCEL_PENDING
        await enqueue_provider_operation(
            db, payment=payment, operation_type=PaymentProviderOperationType.VOID
        )
        add_audit(
            db,
            event_type="WASH_TOPUP_CANCEL_PENDING",
            entity_type="wash_session_top_up",
            entity_id=top_up.id,
            actor_user_id=payment.user_id,
            data=_audit_data(top_up),
        )
        return top_up, None
    command = EquipmentCommand(
        wash_session_id=session.id,
        station_id=session.station_id,
        command_type=EquipmentCommandType.ADD_CREDIT,
        payload={},
        idempotency_key=f"wash-session-top-up:{top_up.id}:add-credit",
        status=EquipmentCommandStatus.PENDING,
        available_at=now,
        expires_at=now + timedelta(seconds=get_settings().equipment_command_ttl_seconds),
    )
    db.add(command)
    await db.flush()
    command.payload = {
        "command_id": str(command.id),
        "wash_session_id": str(session.id),
        "station_id": str(session.station_id),
        "amount_minor": top_up.amount_minor,
        "top_up_id": str(top_up.id),
        "created_at": now.isoformat(),
        "expires_at": command.expires_at.isoformat(),
        "idempotency_key": command.idempotency_key,
        "request_id": f"equipment:{command.id}",
    }
    top_up.equipment_command_id = command.id
    top_up.status = WashSessionTopUpStatus.CREDIT_PENDING
    PaymentStateMachine.transition(
        payment,
        expected_status=PaymentStatus.AUTHORIZED,
        new_status=PaymentStatus.EQUIPMENT_START_PENDING,
        db=db,
    )
    add_audit(
        db,
        event_type="WASH_TOPUP_CREDIT_REQUESTED",
        entity_type="wash_session_top_up",
        entity_id=top_up.id,
        actor_user_id=payment.user_id,
        data=_audit_data(top_up),
    )
    return top_up, command


def _audit_data(top_up: WashSessionTopUp) -> dict[str, str | int | None]:
    return {
        "top_up_id": str(top_up.id),
        "payment_id": str(top_up.payment_id),
        "wash_session_id": str(top_up.wash_session_id),
        "station_id": str(top_up.station_id),
        "amount_minor": top_up.amount_minor,
        "currency": top_up.currency,
        "equipment_command_id": (
            str(top_up.equipment_command_id) if top_up.equipment_command_id else None
        ),
    }


async def synchronize_top_up_with_payment(db: AsyncSession, payment: PaymentTransaction) -> None:
    if payment.purpose != PaymentPurpose.SESSION_TOP_UP:
        return
    top_up = await db.scalar(
        select(WashSessionTopUp).where(WashSessionTopUp.payment_id == payment.id).with_for_update()
    )
    if top_up is None:
        raise ConflictError("top_up_binding_missing", "Top-up binding is unavailable")
    now = datetime.now(UTC)
    event_type: str | None = None
    if payment.status == PaymentStatus.PAID:
        if top_up.credit_applied_at is None:
            top_up.status = WashSessionTopUpStatus.MANUAL_REVIEW
            event_type = "WASH_TOPUP_MANUAL_REVIEW"
        else:
            top_up.status = WashSessionTopUpStatus.SETTLED
            top_up.settled_at = now
            event_type = "WASH_TOPUP_SETTLED"
    elif payment.status == PaymentStatus.CANCELLED:
        if top_up.credit_applied_at is not None:
            top_up.status = WashSessionTopUpStatus.MANUAL_REVIEW
            event_type = "WASH_TOPUP_MANUAL_REVIEW"
        else:
            top_up.status = WashSessionTopUpStatus.CANCELLED
            top_up.cancelled_at = now
            event_type = "WASH_TOPUP_CANCELLED"
    elif payment.status == PaymentStatus.MANUAL_REVIEW:
        top_up.status = WashSessionTopUpStatus.MANUAL_REVIEW
        event_type = "WASH_TOPUP_MANUAL_REVIEW"
    elif payment.status == PaymentStatus.FAILED:
        top_up.status = WashSessionTopUpStatus.FAILED
    if event_type is not None:
        add_audit(
            db,
            event_type=event_type,
            entity_type="wash_session_top_up",
            entity_id=top_up.id,
            actor_user_id=payment.user_id,
            data=_audit_data(top_up),
        )
