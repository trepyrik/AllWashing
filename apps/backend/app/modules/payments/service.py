import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.correlation import current_or_create_request_id
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.errors import ProviderError, to_safe_domain_error
from app.integrations.payment_provider.factory import get_payment_provider_for_account
from app.modules.audit.service import add_audit
from app.modules.car_washes.models import StationStatus
from app.modules.car_washes.schemas import CarWashResponse, StationResponse
from app.modules.payment_accounts.credentials import (
    PaymentCredentialResolver,
    get_payment_credential_resolver,
)
from app.modules.payment_accounts.errors import PaymentAccountEnvironmentMismatch
from app.modules.payment_accounts.resolver import PaymentAccountResolver
from app.modules.payments import repository
from app.modules.payments.models import PaymentStatus, PaymentTransaction
from app.modules.payments.schemas import PaymentCreate, PaymentResponse
from app.modules.payments.state_machine import PaymentStateMachine
from app.modules.reservations.models import ReservationStatus
from app.modules.reservations.repository import get_owned
from app.modules.reservations.service import ALLOWED_PAYMENT_AMOUNTS_MINOR, is_expired
from app.modules.users.models import User

logger = structlog.get_logger()


def payload_hash(payload: PaymentCreate) -> str:
    canonical = payload.model_dump_json(exclude_none=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def validate_allowed_amount(amount_minor: int) -> None:
    if amount_minor not in ALLOWED_PAYMENT_AMOUNTS_MINOR:
        raise ConflictError("payment_amount_not_allowed", "Payment amount is not allowed")


def to_response(payment: PaymentTransaction) -> PaymentResponse:
    manual_review = payment.status == PaymentStatus.MANUAL_REVIEW
    return PaymentResponse(
        payment_id=payment.id,
        status=payment.status.value,
        amount_minor=payment.amount_minor,
        bonus_amount_minor=payment.bonus_amount_minor,
        card_amount_minor=payment.card_amount_minor,
        currency=payment.currency,
        checkout_url=payment.checkout_url,
        expires_at=payment.checkout_expires_at,
        station=StationResponse.model_validate(payment.station) if payment.station else None,
        car_wash=CarWashResponse.model_validate(payment.car_wash) if payment.car_wash else None,
        failure_reason="Payment needs support review" if manual_review else payment.failure_message,
        support_reference_id=payment.id if manual_review else None,
    )


async def create_payment(
    db: AsyncSession,
    *,
    user: User,
    payload: PaymentCreate,
    idempotency_key: str,
    provider: PaymentProvider | None = None,
    credential_resolver: PaymentCredentialResolver | None = None,
    account_resolver: PaymentAccountResolver | None = None,
) -> PaymentResponse:
    request_hash = payload_hash(payload)
    request_id = current_or_create_request_id()
    now = datetime.now(UTC)
    provider_error: ProviderError | None = None
    async with db.begin():
        existing = await repository.get_by_idempotency(db, user_id=user.id, key=idempotency_key)
        if existing:
            if existing.request_hash != request_hash:
                raise ConflictError(
                    "idempotency_key_reused", "Idempotency-Key was used with another payload"
                )
            return to_response(existing)
        reservation = await get_owned(db, payload.reservation_id, user.id, lock=True)
        if reservation is None:
            raise NotFoundError("reservation_not_found", "Reservation not found")
        existing = await repository.get_by_idempotency(db, user_id=user.id, key=idempotency_key)
        if existing:
            if existing.request_hash != request_hash:
                raise ConflictError(
                    "idempotency_key_reused", "Idempotency-Key was used with another payload"
                )
            return to_response(existing)
        if reservation.status != ReservationStatus.ACTIVE:
            raise ConflictError("reservation_not_active", "Reservation is not active")
        if is_expired(reservation, now=now):
            reservation.status = ReservationStatus.EXPIRED
            raise ConflictError("reservation_expired", "Reservation has expired")
        station = reservation.station
        if station.status != StationStatus.AVAILABLE:
            raise ConflictError("station_unavailable", "Station is not available")
        if station.active_tariff_version_id != reservation.tariff_version_id:
            raise ConflictError("tariff_changed", "Station tariff no longer matches reservation")
        validate_allowed_amount(payload.amount_minor)
        if payload.bonus_amount_minor > user.bonus_balance_minor:
            raise ConflictError("insufficient_bonus_balance", "Insufficient bonus balance")
        if payload.bonus_amount_minor > payload.amount_minor:
            raise ConflictError("invalid_bonus_amount", "Bonus amount exceeds payment amount")
        wash = station.car_wash
        if wash.company_id is None:
            raise ConflictError("company_unavailable", "Car wash company is unavailable")
        resolver = account_resolver or PaymentAccountResolver(db)
        account = await resolver.resolve_for_station(
            station.id,
            expected_company_id=wash.company_id,
            lock=True,
        )
        credentials = credential_resolver or get_payment_credential_resolver()
        if provider is None:
            selected_provider = await get_payment_provider_for_account(account, credentials)
        else:
            if provider.name != account.provider:
                raise PaymentAccountEnvironmentMismatch()
            await credentials.resolve(account.credential_reference)
            selected_provider = provider
        checkout_expires_at = now + timedelta(seconds=get_settings().payment_checkout_ttl_seconds)
        payment = PaymentTransaction(
            user_id=user.id,
            company_id=wash.company_id,
            car_wash_id=wash.id,
            station_id=station.id,
            reservation_id=reservation.id,
            tariff_version_id=reservation.tariff_version_id,
            provider=account.provider,
            provider_account_id=account.id,
            provider_merchant_id=account.external_merchant_id,
            amount_minor=payload.amount_minor,
            bonus_amount_minor=payload.bonus_amount_minor,
            card_amount_minor=payload.amount_minor - payload.bonus_amount_minor,
            currency="BYN",
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            payment_method=payload.payment_method,
            save_card=payload.save_card,
            checkout_expires_at=checkout_expires_at,
        )
        payment.station = station
        payment.car_wash = wash
        db.add(payment)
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
                request_id=request_id,
                expires_at=checkout_expires_at,
            )
        except ProviderError as exc:
            provider_error = exc
            ambiguous = exc.ambiguous
            PaymentStateMachine.transition(
                payment,
                expected_status=PaymentStatus.CHECKOUT_PENDING,
                new_status=(PaymentStatus.MANUAL_REVIEW if ambiguous else PaymentStatus.FAILED),
                db=db,
                failure_code=("provider_state_ambiguous" if ambiguous else exc.code),
                failure_message=(
                    "Payment status requires support review" if ambiguous else exc.public_message
                ),
            )
            add_audit(
                db,
                event_type="payment_provider_error",
                entity_type="payment",
                entity_id=payment.id,
                actor_user_id=user.id,
                data={
                    "request_id": request_id,
                    "provider_request_id": exc.provider_request_id,
                    "provider_error": exc.code,
                    "ambiguous": ambiguous,
                },
            )
            logger.warning(
                "payment_authorization_provider_error",
                request_id=request_id,
                payment_id=str(payment.id),
                provider_request_id=exc.provider_request_id,
                provider_error=exc.code,
                ambiguous=ambiguous,
            )
        else:
            payment.provider_payment_id = authorization.provider_payment_id
            payment.checkout_url = authorization.checkout_url
            PaymentStateMachine.transition(
                payment,
                expected_status=PaymentStatus.CHECKOUT_PENDING,
                new_status=(
                    PaymentStatus.CUSTOMER_ACTION_REQUIRED
                    if authorization.customer_action_required
                    else PaymentStatus.AUTHORIZATION_PENDING
                ),
                db=db,
            )
            logger.info(
                "payment_authorization_created",
                request_id=request_id,
                payment_id=str(payment.id),
                provider_payment_id=authorization.provider_payment_id,
                provider_request_id=authorization.provider_request_id,
            )
        reservation.status = ReservationStatus.CONSUMED
        reservation.consumed_at = now
        user.bonus_balance_minor -= payload.bonus_amount_minor
        add_audit(
            db,
            event_type="payment_created",
            entity_type="payment",
            entity_id=payment.id,
            actor_user_id=user.id,
            data={"reservation_id": str(reservation.id), "amount_minor": payment.amount_minor},
        )
    if provider_error is not None:
        raise to_safe_domain_error(provider_error)
    return to_response(payment)


async def get_payment(db: AsyncSession, *, payment_id: UUID, user: User) -> PaymentResponse:
    payment = await repository.get_visible(db, payment_id=payment_id, user=user)
    if payment is None:
        raise ForbiddenError("payment_unavailable", "Payment is unavailable")
    return to_response(payment)
