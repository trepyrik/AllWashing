from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, exists, func, literal_column, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.sql.elements import ColumnElement

from app.core.database import SessionFactory, get_db
from app.core.dependencies import get_optional_current_user
from app.modules.car_washes.models import (
    CarWash,
    StationQrCode,
    TariffPlan,
    TariffRate,
    TariffVersion,
    WashStation,
)
from app.modules.car_washes.schemas import (
    CarWashDetailResponse,
    CarWashMapResponse,
    CarWashResponse,
    QrResolveResponse,
    StationResponse,
    TariffRateResponse,
    TariffVersionResponse,
)
from app.modules.subscriptions.models import (
    SubscriptionPlan,
    SubscriptionPlanCarWash,
    SubscriptionPlanCode,
)
from app.modules.subscriptions.service import (
    PLAN_LEVEL,
    get_effective_subscription,
    require_wash_access,
)
from app.modules.users.models import User

router = APIRouter(tags=["car-washes"])
Db = Annotated[AsyncSession, Depends(get_db)]
OptionalUser = Annotated[User | None, Depends(get_optional_current_user)]
# Spatial bounds are the primary scalability control. This is only a defensive
# ceiling for pathological dense viewports and is surfaced as `truncated`.
MAP_MAX_ITEMS = 5_000
MINSK_CITY_NAMES = ("минск", "minsk", "мінск")


def _active_plan_exists(plan: SubscriptionPlanCode) -> ColumnElement[bool]:
    return exists(
        select(SubscriptionPlanCarWash.id)
        .join(SubscriptionPlan, SubscriptionPlan.id == SubscriptionPlanCarWash.plan_id)
        .where(
            SubscriptionPlanCarWash.car_wash_id == CarWash.id,
            SubscriptionPlan.code == plan,
            SubscriptionPlan.is_active.is_(True),
        )
    )


def _required_plan_filter(plan: SubscriptionPlanCode) -> ColumnElement[bool]:
    free = _active_plan_exists(SubscriptionPlanCode.FREE)
    plus = _active_plan_exists(SubscriptionPlanCode.PLUS)
    if plan == SubscriptionPlanCode.FREE:
        return and_(CarWash.is_integrated.is_(True), free)
    if plan == SubscriptionPlanCode.PLUS:
        return and_(CarWash.is_integrated.is_(True), ~free, plus)
    return and_(CarWash.is_integrated.is_(True), ~free, ~plus)


async def _required_plans(
    db: AsyncSession, wash_ids: list[UUID]
) -> dict[UUID, SubscriptionPlanCode]:
    rows = (
        await db.execute(
            select(SubscriptionPlanCarWash.car_wash_id, SubscriptionPlan.code)
            .join(SubscriptionPlan, SubscriptionPlan.id == SubscriptionPlanCarWash.plan_id)
            .where(
                SubscriptionPlanCarWash.car_wash_id.in_(wash_ids),
                SubscriptionPlan.is_active.is_(True),
            )
        )
    ).all()
    result = {wash_id: SubscriptionPlanCode.MAX for wash_id in wash_ids}
    for wash_id, code in rows:
        if PLAN_LEVEL[code] < PLAN_LEVEL[result[wash_id]]:
            result[wash_id] = code
    return result


def _wash_response(
    wash: CarWash,
    *,
    distance_meters: int | None,
    available_count: int,
    station_count: int,
    current: SubscriptionPlanCode,
    required: SubscriptionPlanCode | None,
) -> CarWashResponse:
    item = CarWashResponse.model_validate(wash)
    item.distance_meters = distance_meters
    item.available_stations_count = available_count
    item.stations_count = station_count
    item.current_plan = current.value
    item.required_plan = required.value if required else None
    item.source = wash.external_source or "allwashing"
    item.is_integrated = wash.is_integrated
    item.opening_hours = wash.opening_hours
    item.phone = wash.phone
    item.website = wash.website
    item.operator = wash.operator
    item.brand = wash.brand
    item.self_service = wash.self_service
    item.is_accessible = bool(
        wash.is_integrated and required and PLAN_LEVEL[current] >= PLAN_LEVEL[required]
    )
    return item


@router.get("/car-washes/map", response_model=CarWashMapResponse)
async def map_washes(
    db: Db,
    user: OptionalUser,
    south: float = Query(ge=-90, le=90),
    west: float = Query(ge=-180, le=180),
    north: float = Query(ge=-90, le=90),
    east: float = Query(ge=-180, le=180),
    source: Literal["all", "integrated", "catalog"] = "all",
    access: Literal["all", "mine"] = "all",
    sort: Literal["recommended", "nearest", "access", "price"] = "recommended",
    plan: SubscriptionPlanCode | None = None,
    available_only: bool = False,
    zoom: float | None = Query(default=None, ge=0, le=24),
) -> CarWashMapResponse:
    del zoom  # Reserved for density/clustering policy; authorization never depends on it.
    if south >= north:
        raise HTTPException(status_code=422, detail="south must be less than north")
    if west >= east:
        raise HTTPException(
            status_code=422,
            detail="west must be less than east; antimeridian bounds are not supported",
        )
    current = (await get_effective_subscription(db, user.id if user else None)).plan.code
    envelope = func.ST_MakeEnvelope(west, south, east, north, 4326)
    location: ColumnElement[Any] = literal_column("car_washes.location")
    filters: list[ColumnElement[bool]] = [
        CarWash.is_active.is_(True),
        func.lower(CarWash.city).in_(MINSK_CITY_NAMES),
        location.op("&&")(envelope),
    ]
    if source == "integrated":
        filters.append(CarWash.is_integrated.is_(True))
    elif source == "catalog":
        filters.append(CarWash.is_integrated.is_(False))
    if plan is not None:
        filters.append(_required_plan_filter(plan))
    if access == "mine":
        if current == SubscriptionPlanCode.MAX:
            filters.append(CarWash.is_integrated.is_(True))
        elif current == SubscriptionPlanCode.PLUS:
            filters.append(
                and_(
                    CarWash.is_integrated.is_(True),
                    or_(
                        _active_plan_exists(SubscriptionPlanCode.FREE),
                        _active_plan_exists(SubscriptionPlanCode.PLUS),
                    ),
                )
            )
        else:
            filters.append(
                and_(
                    CarWash.is_integrated.is_(True),
                    _active_plan_exists(SubscriptionPlanCode.FREE),
                )
            )
    if available_only:
        filters.append(
            exists(
                select(WashStation.id).where(
                    WashStation.car_wash_id == CarWash.id,
                    WashStation.status == "AVAILABLE",
                )
            )
        )

    total_count = int(await db.scalar(select(func.count(CarWash.id)).where(*filters)) or 0)
    available_count = func.count(WashStation.id).filter(WashStation.status == "AVAILABLE")
    station_count = func.count(WashStation.id)
    if sort == "nearest":
        center = func.ST_SetSRID(func.ST_MakePoint((west + east) / 2, (south + north) / 2), 4326)
        ordering = [func.ST_DistanceSphere(location, center), CarWash.name, CarWash.id]
    elif sort == "access":
        ordering = [CarWash.is_integrated.desc(), CarWash.name, CarWash.id]
    elif sort == "price":
        ordering = [
            CarWash.minimum_price_minor.is_(None),
            CarWash.minimum_price_minor,
            CarWash.name,
            CarWash.id,
        ]
    else:
        ordering = [
            CarWash.is_integrated.desc(),
            available_count.desc(),
            CarWash.name,
            CarWash.id,
        ]
    rows = (
        await db.execute(
            select(
                CarWash,
                available_count.label("available_count"),
                station_count.label("station_count"),
            )
            .outerjoin(WashStation, WashStation.car_wash_id == CarWash.id)
            .where(*filters)
            .group_by(CarWash.id)
            .order_by(*ordering)
            .limit(MAP_MAX_ITEMS + 1)
        )
    ).all()
    truncated = len(rows) > MAP_MAX_ITEMS
    rows = rows[:MAP_MAX_ITEMS]
    wash_ids = [row[0].id for row in rows]
    required_by_wash = await _required_plans(db, wash_ids) if wash_ids else {}
    items: list[CarWashResponse] = []
    for wash, available, total in rows:
        items.append(
            _wash_response(
                wash,
                distance_meters=None,
                available_count=int(available),
                station_count=int(total),
                current=current,
                required=required_by_wash[wash.id] if wash.is_integrated else None,
            )
        )
    return CarWashMapResponse(items=items, count=total_count, truncated=truncated)


@router.get("/car-washes/nearby", response_model=list[CarWashResponse])
async def nearby(
    db: Db,
    user: OptionalUser,
    lat: float | None = Query(default=None, ge=-90, le=90),
    lon: float | None = Query(default=None, ge=-180, le=180),
    radius: int = Query(default=10_000, ge=100, le=100_000),
    sort: Literal["recommended", "nearest", "access", "price"] = "recommended",
    access: Literal["all", "mine"] = "all",
    source: Literal["all", "integrated", "catalog"] = "all",
    plan: SubscriptionPlanCode | None = None,
) -> list[CarWashResponse]:
    if (lat is None) != (lon is None):
        raise HTTPException(status_code=422, detail="lat and lon must be supplied together")
    available_count = func.count(WashStation.id).filter(WashStation.status == "AVAILABLE")
    station_count = func.count(WashStation.id)
    distance = None
    query = (
        select(
            CarWash, available_count.label("available_count"), station_count.label("station_count")
        )
        .outerjoin(WashStation, WashStation.car_wash_id == CarWash.id)
        .where(CarWash.is_active.is_(True))
        .group_by(CarWash.id)
    )
    if source == "integrated":
        query = query.where(CarWash.is_integrated.is_(True))
    elif source == "catalog":
        query = query.where(CarWash.is_integrated.is_(False))
    if lat is not None and lon is not None:
        origin = func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326)
        wash_point = func.ST_SetSRID(func.ST_MakePoint(CarWash.longitude, CarWash.latitude), 4326)
        distance = func.ST_DistanceSphere(wash_point, origin)
        query = query.add_columns(distance.label("distance_meters")).where(distance <= radius)
    catalog_query = query.where(CarWash.is_integrated.is_(False)) if source == "all" else None
    if distance is not None:
        query = query.order_by(distance, CarWash.name, CarWash.id)
        if catalog_query is not None:
            catalog_query = catalog_query.order_by(distance, CarWash.name, CarWash.id)
    else:
        query = query.order_by(CarWash.name, CarWash.id)
        if catalog_query is not None:
            catalog_query = catalog_query.order_by(CarWash.name, CarWash.id)
    query = query.limit(500)
    rows = list((await db.execute(query)).all())
    if catalog_query is not None:
        catalog_rows = (await db.execute(catalog_query.limit(500))).all()
        rows_by_id = {row[0].id: row for row in rows}
        rows_by_id.update({row[0].id: row for row in catalog_rows})
        rows = list(rows_by_id.values())
    wash_ids = [row[0].id for row in rows]
    required_by_wash = await _required_plans(db, wash_ids) if wash_ids else {}
    current = (await get_effective_subscription(db, user.id if user else None)).plan.code
    result: list[CarWashResponse] = []
    for row in rows:
        wash, available, total = row[0], int(row[1]), int(row[2])
        distance_value = round(float(row[3])) if distance is not None else None
        required = required_by_wash[wash.id] if wash.is_integrated else None
        item = _wash_response(
            wash,
            distance_meters=distance_value,
            available_count=available,
            station_count=total,
            current=current,
            required=required,
        )
        if access == "mine" and not item.is_accessible:
            continue
        if plan is not None and required != plan:
            continue
        result.append(item)
    if sort == "nearest":
        result.sort(
            key=lambda item: (
                item.distance_meters is None,
                item.distance_meters or 0,
                item.name,
                str(item.id),
            )
        )
    elif sort == "access":
        result.sort(key=lambda item: (not item.is_accessible, item.name, str(item.id)))
    elif sort == "price":
        result.sort(
            key=lambda item: (
                item.minimum_price_minor is None,
                item.minimum_price_minor or 0,
                item.name,
                str(item.id),
            )
        )
    else:
        result.sort(
            key=lambda item: (
                not item.is_accessible,
                item.available_stations_count == 0,
                item.distance_meters is None,
                item.distance_meters or 0,
                item.name,
                str(item.id),
            )
        )
    return result


@router.get("/car-washes/{car_wash_id}", response_model=CarWashDetailResponse)
async def get_car_wash(car_wash_id: UUID, db: Db, user: OptionalUser) -> CarWashDetailResponse:
    wash = await db.scalar(
        select(CarWash).where(CarWash.id == car_wash_id).options(selectinload(CarWash.stations))
    )
    if wash is None or not wash.is_active:
        raise HTTPException(status_code=404, detail="Car wash not found")
    current = (await get_effective_subscription(db, user.id if user else None)).plan.code
    required = (await _required_plans(db, [wash.id]))[wash.id] if wash.is_integrated else None
    base = _wash_response(
        wash,
        distance_meters=None,
        available_count=sum(station.status.value == "AVAILABLE" for station in wash.stations),
        station_count=len(wash.stations),
        current=current,
        required=required,
    )
    return CarWashDetailResponse(
        **base.model_dump(),
        stations=[StationResponse.model_validate(item) for item in wash.stations],
        programs=[
            TariffRateResponse(
                program_id=rate.program_id,
                program_code=rate.program.code,
                program_name=rate.program.name,
                price_minor_per_minute=rate.price_minor_per_minute,
                billing_interval_ms=rate.billing_interval_ms,
            )
            for rate in (
                await db.scalars(
                    select(TariffRate)
                    .join(TariffVersion, TariffVersion.id == TariffRate.tariff_version_id)
                    .join(TariffPlan, TariffPlan.id == TariffVersion.tariff_plan_id)
                    .where(
                        TariffPlan.car_wash_id == wash.id,
                        TariffVersion.status == "PUBLISHED",
                    )
                    .options(selectinload(TariffRate.program))
                )
            ).all()
        ],
    )


@router.get("/qr/{token}", response_model=QrResolveResponse)
async def resolve_qr(token: str, user: OptionalUser) -> QrResolveResponse:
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
        await require_wash_access(session, user_id=user.id if user else None, car_wash_id=wash.id)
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
            car_wash=_wash_response(
                wash,
                distance_meters=None,
                available_count=1 if station.status.value == "AVAILABLE" else 0,
                station_count=1,
                current=(
                    await get_effective_subscription(session, user.id if user else None)
                ).plan.code,
                required=(await _required_plans(session, [wash.id]))[wash.id],
            ),
            station=StationResponse.model_validate(station),
            tariff=tariff_response,
            allowed_top_up_amounts_minor=[500, 1000, 1500, 2000],
        )
