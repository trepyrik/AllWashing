from math import asin, cos, radians, sin, sqrt
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.core.database import SessionFactory
from app.modules.car_washes.models import CarWash
from app.modules.car_washes.schemas import CarWashResponse

router = APIRouter(prefix="/car-washes", tags=["car-washes"])


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    radius = 6_371_000
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    return round(2 * radius * asin(sqrt(a)))


@router.get("/nearby", response_model=list[CarWashResponse])
async def nearby(
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
    radius: int = Query(default=10_000, ge=100, le=100_000),
) -> list[CarWashResponse]:
    # Bootstrap implementation. Sprint 2 replaces this with PostGIS ST_DWithin + GIST index.
    async with SessionFactory() as session:
        washes = list((await session.scalars(select(CarWash).where(CarWash.is_active.is_(True)))).all())
    result: list[CarWashResponse] = []
    for wash in washes:
        distance = haversine_meters(lat, lon, wash.latitude, wash.longitude)
        if distance <= radius:
            item = CarWashResponse.model_validate(wash)
            item.distance_meters = distance
            result.append(item)
    result.sort(key=lambda item: item.distance_meters or 0)
    return result


@router.get("/{car_wash_id}", response_model=CarWashResponse)
async def get_car_wash(car_wash_id: UUID) -> CarWash:
    async with SessionFactory() as session:
        wash = await session.get(CarWash, car_wash_id)
    if wash is None or not wash.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Car wash not found")
    return wash
