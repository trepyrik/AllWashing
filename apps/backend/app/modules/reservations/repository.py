from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.car_washes.models import TariffRate, TariffVersion, WashStation
from app.modules.reservations.models import ReservationStatus, StationReservation


async def lock_station(db: AsyncSession, station_id: UUID) -> WashStation | None:
    return cast(
        WashStation | None,
        await db.scalar(
            select(WashStation)
            .where(WashStation.id == station_id)
            .options(selectinload(WashStation.car_wash))
            .with_for_update()
        ),
    )


async def get_tariff_snapshot(db: AsyncSession, tariff_id: UUID) -> TariffVersion | None:
    return cast(
        TariffVersion | None,
        await db.scalar(
            select(TariffVersion)
            .where(TariffVersion.id == tariff_id)
            .options(selectinload(TariffVersion.rates).selectinload(TariffRate.program))
        ),
    )


async def expire_station_reservations(db: AsyncSession, station_id: UUID, now: datetime) -> None:
    await db.execute(
        update(StationReservation)
        .where(
            StationReservation.station_id == station_id,
            StationReservation.status == ReservationStatus.ACTIVE,
            StationReservation.expires_at <= now,
        )
        .values(status=ReservationStatus.EXPIRED, updated_at=now)
    )


async def get_active_for_station(db: AsyncSession, station_id: UUID) -> StationReservation | None:
    return cast(
        StationReservation | None,
        await db.scalar(
            select(StationReservation).where(
                StationReservation.station_id == station_id,
                StationReservation.status == ReservationStatus.ACTIVE,
            )
        ),
    )


async def get_owned(
    db: AsyncSession, reservation_id: UUID, user_id: UUID, *, lock: bool = False
) -> StationReservation | None:
    query = (
        select(StationReservation)
        .where(
            StationReservation.id == reservation_id,
            StationReservation.user_id == user_id,
        )
        .options(
            selectinload(StationReservation.station).selectinload(WashStation.car_wash),
            selectinload(StationReservation.tariff_version)
            .selectinload(TariffVersion.rates)
            .selectinload(TariffRate.program),
        )
    )
    if lock:
        query = query.with_for_update()
    return cast(StationReservation | None, await db.scalar(query))
