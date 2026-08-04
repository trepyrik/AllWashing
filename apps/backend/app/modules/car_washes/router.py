from math import asin, cos, radians, sin, sqrt
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.database import SessionFactory
from app.modules.car_washes.models import (
    CarWash,
    StationQrCode,
    TariffRate,
    TariffVersion,
    WashStation,
)
from app.modules.car_washes.schemas import (
    CarWashResponse,
    QrResolveResponse,
    StationResponse,
    TariffRateResponse,
    TariffVersionResponse,
)

router = APIRouter(tags=["car-washes"])


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    radius = 6_371_000
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    return round(2 * radius * asin(sqrt(a)))


@router.get("/car-washes/nearby", response_model=list[CarWashResponse])
async def nearby(
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
    radius: int = Query(default=10_000, ge=100, le=100_000),
) -> list[CarWashResponse]:
    async with SessionFactory() as session:
        washes = list(
            (await session.scalars(select(CarWash).where(CarWash.is_active.is_(True)))).all()
        )
    result = []
    for wash in washes:
        distance = haversine_meters(lat, lon, wash.latitude, wash.longitude)
        if distance <= radius:
            item = CarWashResponse.model_validate(wash)
            item.distance_meters = distance
            result.append(item)
    return sorted(result, key=lambda item: item.distance_meters or 0)


@router.get("/car-washes/{car_wash_id}", response_model=CarWashResponse)
async def get_car_wash(car_wash_id: UUID) -> CarWash:
    async with SessionFactory() as session:
        wash = await session.get(CarWash, car_wash_id)
    if wash is None or not wash.is_active:
        raise HTTPException(status_code=404, detail="Car wash not found")
    return wash


@router.get("/qr/{token}", response_model=QrResolveResponse)
async def resolve_qr(token: str) -> QrResolveResponse:
    async with SessionFactory() as session:
        qr = await session.scalar(
            select(StationQrCode)
            .where(StationQrCode.public_token == token, StationQrCode.is_active.is_(True))
            .options(selectinload(StationQrCode.station).selectinload(WashStation.car_wash))
        )
        if qr is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="QR code not found")
        station = qr.station
        wash = station.car_wash
        tariff_response = None
        if station.active_tariff_version_id:
            version = await session.scalar(
                select(TariffVersion)
                .where(TariffVersion.id == station.active_tariff_version_id)
                .options(selectinload(TariffVersion.rates).selectinload(TariffRate.program))
            )
            if version:
                tariff_response = TariffVersionResponse(
                    id=version.id,
                    version=version.version,
                    status=version.status.value,
                    effective_from=version.effective_from,
                    rates=[
                        TariffRateResponse(
                            program_id=r.program_id,
                            program_code=r.program.code,
                            program_name=r.program.name,
                            price_minor_per_minute=r.price_minor_per_minute,
                            billing_interval_ms=r.billing_interval_ms,
                        )
                        for r in version.rates
                    ],
                )
        return QrResolveResponse(
            qr_version=qr.version,
            car_wash=CarWashResponse.model_validate(wash),
            station=StationResponse.model_validate(station),
            tariff=tariff_response,
            allowed_top_up_amounts_minor=[500, 1000, 1500, 2000],
        )
