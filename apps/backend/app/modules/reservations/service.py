from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError
from app.modules.audit.service import add_audit
from app.modules.car_washes.models import StationStatus, TariffVersionStatus
from app.modules.car_washes.schemas import (
    StationResponse,
    TariffRateResponse,
    TariffVersionResponse,
)
from app.modules.reservations import repository
from app.modules.reservations.models import ReservationStatus, StationReservation
from app.modules.reservations.schemas import ReservationResponse
from app.modules.subscriptions.service import require_wash_access

ALLOWED_PAYMENT_AMOUNTS_MINOR = [500, 1000, 1500, 2000]


def utc_now() -> datetime:
    return datetime.now(UTC)


def is_expired(reservation: StationReservation, *, now: datetime | None = None) -> bool:
    return reservation.expires_at <= (now or utc_now())


def _response(reservation: StationReservation) -> ReservationResponse:
    version = reservation.tariff_version
    return ReservationResponse(
        reservation_id=reservation.id,
        station_id=reservation.station_id,
        tariff_version_id=reservation.tariff_version_id,
        status=reservation.status.value,
        expires_at=reservation.expires_at,
        allowed_payment_amounts_minor=ALLOWED_PAYMENT_AMOUNTS_MINOR,
        station=StationResponse.model_validate(reservation.station),
        tariff=TariffVersionResponse(
            id=version.id,
            version=version.version,
            status=version.status.value,
            effective_from=version.effective_from,
            rates=[
                TariffRateResponse(
                    program_id=rate.program_id,
                    program_code=rate.program.code,
                    program_name=rate.program.name,
                    price_minor_per_minute=rate.price_minor_per_minute,
                    billing_interval_ms=rate.billing_interval_ms,
                )
                for rate in version.rates
            ],
        ),
    )


async def create_reservation(
    db: AsyncSession, *, station_id: UUID, user_id: UUID
) -> ReservationResponse:
    now = utc_now()
    async with db.begin():
        station = await repository.lock_station(db, station_id)
        if station is None:
            raise NotFoundError("station_not_found", "Station not found")
        if station.status != StationStatus.AVAILABLE:
            raise ConflictError("station_unavailable", "Station is not available")
        if not station.car_wash.is_active:
            raise ConflictError("car_wash_disabled", "Car wash is disabled")
        await require_wash_access(db, user_id=user_id, car_wash_id=station.car_wash_id)
        if station.active_tariff_version_id is None:
            raise ConflictError("tariff_unavailable", "No active tariff is configured")
        tariff = await repository.get_tariff_snapshot(db, station.active_tariff_version_id)
        if tariff is None or tariff.status != TariffVersionStatus.PUBLISHED:
            raise ConflictError("tariff_unavailable", "No active tariff is configured")
        await repository.expire_station_reservations(db, station_id, now)
        if await repository.get_active_for_station(db, station_id):
            raise ConflictError("station_reserved", "Station already has an active reservation")
        reservation = StationReservation(
            station_id=station_id,
            user_id=user_id,
            tariff_version_id=tariff.id,
            expires_at=now + timedelta(seconds=get_settings().station_reservation_ttl_seconds),
        )
        reservation.station = station
        reservation.tariff_version = tariff
        db.add(reservation)
        await db.flush()
        add_audit(
            db,
            event_type="reservation_created",
            entity_type="station_reservation",
            entity_id=reservation.id,
            actor_user_id=user_id,
            data={"station_id": str(station_id)},
        )
    return _response(reservation)


async def cancel_reservation(
    db: AsyncSession, *, reservation_id: UUID, user_id: UUID
) -> ReservationResponse:
    now = utc_now()
    async with db.begin():
        reservation = await repository.get_owned(db, reservation_id, user_id, lock=True)
        if reservation is None:
            raise NotFoundError("reservation_not_found", "Reservation not found")
        if reservation.status != ReservationStatus.ACTIVE:
            raise ConflictError("reservation_not_active", "Reservation is not active")
        if is_expired(reservation, now=now):
            reservation.status = ReservationStatus.EXPIRED
            reservation.updated_at = now
            raise ConflictError("reservation_expired", "Reservation has expired")
        reservation.status = ReservationStatus.CANCELLED
        reservation.cancelled_at = now
        reservation.updated_at = now
        add_audit(
            db,
            event_type="reservation_cancelled",
            entity_type="station_reservation",
            entity_id=reservation.id,
            actor_user_id=user_id,
        )
    return _response(reservation)


async def get_reservation(
    db: AsyncSession, *, reservation_id: UUID, user_id: UUID
) -> ReservationResponse:
    reservation = await repository.get_owned(db, reservation_id, user_id)
    if reservation is None:
        raise NotFoundError("reservation_not_found", "Reservation not found")
    return _response(reservation)


async def cleanup_expired(db: AsyncSession) -> int:
    result = await db.execute(
        update(StationReservation)
        .where(
            StationReservation.status == ReservationStatus.ACTIVE,
            StationReservation.expires_at <= utc_now(),
        )
        .values(status=ReservationStatus.EXPIRED, updated_at=utc_now())
    )
    await db.commit()
    return cast(CursorResult[Any], result).rowcount or 0
