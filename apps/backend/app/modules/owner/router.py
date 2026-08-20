from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.authorization import require_roles
from app.core.database import get_db
from app.modules.car_washes.models import (
    CarWash,
    Company,
    CompanyStatus,
    CompanyUser,
    StationQrCode,
    StationStatus,
    TariffPlan,
    TariffRate,
    TariffVersion,
    TariffVersionStatus,
    WashProgram,
    WashStation,
)
from app.modules.car_washes.schemas import (
    CarWashCreate,
    CarWashResponse,
    CompanyCreate,
    CompanyResponse,
    OwnerCarWashOverview,
    OwnerDashboardResponse,
    StationCreate,
    StationResponse,
    TariffRateResponse,
    TariffVersionCreate,
    TariffVersionResponse,
)
from app.modules.users.models import User, UserRole

router = APIRouter(prefix="/owner", tags=["owner"])
OwnerUser = Annotated[
    User,
    Depends(
        require_roles(
            UserRole.OWNER,
            UserRole.PLATFORM_ADMIN,
            UserRole.SUPER_ADMIN,
        )
    ),
]
Db = Annotated[AsyncSession, Depends(get_db)]


async def _company_ids_for_user(db: AsyncSession, user: User) -> list[UUID] | None:
    if user.role in {UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN}:
        return None
    return list(
        (
            await db.scalars(
                select(CompanyUser.company_id).where(CompanyUser.user_id == user.id)
            )
        ).all()
    )


async def _get_accessible_wash(
    db: AsyncSession,
    user: User,
    car_wash_id: UUID,
    *,
    active_only: bool = False,
) -> CarWash | None:
    statement = select(CarWash).where(CarWash.id == car_wash_id)
    company_ids = await _company_ids_for_user(db, user)
    if company_ids is not None:
        statement = statement.where(CarWash.company_id.in_(company_ids))
    if active_only:
        statement = statement.where(CarWash.is_active.is_(True))
    return await db.scalar(statement)


async def _get_accessible_station(
    db: AsyncSession,
    user: User,
    station_id: UUID,
) -> WashStation | None:
    statement = (
        select(WashStation)
        .join(CarWash)
        .where(WashStation.id == station_id)
    )
    company_ids = await _company_ids_for_user(db, user)
    if company_ids is not None:
        statement = statement.where(CarWash.company_id.in_(company_ids))
    return await db.scalar(statement)


async def _current_tariff(
    db: AsyncSession,
    car_wash_id: UUID,
) -> TariffVersionResponse | None:
    version = await db.scalar(
        select(TariffVersion)
        .join(TariffPlan)
        .where(
            TariffPlan.car_wash_id == car_wash_id,
            TariffVersion.status == TariffVersionStatus.PUBLISHED,
        )
        .options(selectinload(TariffVersion.rates).selectinload(TariffRate.program))
        .order_by(TariffVersion.version.desc())
        .limit(1)
    )
    if version is None:
        return None
    rates = sorted(version.rates, key=lambda rate: rate.program.code)
    return TariffVersionResponse(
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
            for rate in rates
        ],
    )


@router.get("/dashboard", response_model=OwnerDashboardResponse)
async def get_dashboard(db: Db, user: OwnerUser) -> OwnerDashboardResponse:
    company_ids = await _company_ids_for_user(db, user)
    car_wash_filters = [CarWash.is_active.is_(True)]
    if company_ids is not None:
        car_wash_filters.append(CarWash.company_id.in_(company_ids))
    car_washes_count = await db.scalar(
        select(func.count(CarWash.id)).where(*car_wash_filters)
    )
    stations_count = await db.scalar(
        select(func.count(WashStation.id))
        .join(CarWash)
        .where(*car_wash_filters)
    )
    available_stations_count = await db.scalar(
        select(func.count(WashStation.id))
        .join(CarWash)
        .where(
            *car_wash_filters,
            WashStation.status == StationStatus.AVAILABLE,
        )
    )
    return OwnerDashboardResponse(
        car_washes_count=car_washes_count or 0,
        stations_count=stations_count or 0,
        available_stations_count=available_stations_count or 0,
    )


@router.get("/car-washes", response_model=list[OwnerCarWashOverview])
async def list_car_washes(db: Db, user: OwnerUser) -> list[OwnerCarWashOverview]:
    company_ids = await _company_ids_for_user(db, user)
    statement = (
        select(CarWash)
        .where(CarWash.is_active.is_(True))
        .options(selectinload(CarWash.stations))
        .order_by(CarWash.name)
    )
    if company_ids is not None:
        statement = statement.where(CarWash.company_id.in_(company_ids))
    washes = list(
        (await db.scalars(statement)).all()
    )
    result: list[OwnerCarWashOverview] = []
    for wash in washes:
        stations = sorted(wash.stations, key=lambda station: station.number)
        result.append(
            OwnerCarWashOverview(
                car_wash=CarWashResponse.model_validate(wash),
                stations=[StationResponse.model_validate(station) for station in stations],
                tariff=await _current_tariff(db, wash.id),
            )
        )
    return result


@router.get(
    "/car-washes/{car_wash_id}/stations",
    response_model=list[StationResponse],
)
async def list_stations(
    car_wash_id: UUID,
    db: Db,
    user: OwnerUser,
) -> list[StationResponse]:
    wash = await _get_accessible_wash(db, user, car_wash_id, active_only=True)
    if wash is None:
        raise HTTPException(status_code=404, detail="Car wash not found")
    stations = list(
        (
            await db.scalars(
                select(WashStation)
                .where(WashStation.car_wash_id == car_wash_id)
                .order_by(WashStation.number)
            )
        ).all()
    )
    return [StationResponse.model_validate(station) for station in stations]


@router.get(
    "/car-washes/{car_wash_id}/tariff",
    response_model=TariffVersionResponse | None,
)
async def get_current_tariff(
    car_wash_id: UUID,
    db: Db,
    user: OwnerUser,
) -> TariffVersionResponse | None:
    wash = await _get_accessible_wash(db, user, car_wash_id, active_only=True)
    if wash is None:
        raise HTTPException(status_code=404, detail="Car wash not found")
    return await _current_tariff(db, car_wash_id)


@router.get("/companies", response_model=list[CompanyResponse])
async def list_companies(db: Db, user: OwnerUser) -> list[CompanyResponse]:
    company_ids = await _company_ids_for_user(db, user)
    statement = select(Company).order_by(Company.name)
    if company_ids is not None:
        statement = statement.where(Company.id.in_(company_ids))
    companies = list((await db.scalars(statement)).all())
    return [CompanyResponse.model_validate(company) for company in companies]


@router.post("/companies", response_model=CompanyResponse, status_code=201)
async def create_company(payload: CompanyCreate, db: Db, user: OwnerUser) -> Company:
    company = Company(**payload.model_dump(), status=CompanyStatus.ACTIVE)
    db.add(company)
    await db.flush()
    db.add(CompanyUser(company_id=company.id, user_id=user.id, role="OWNER"))
    await db.commit()
    await db.refresh(company)
    return company


@router.post("/car-washes", response_model=CarWashResponse, status_code=201)
async def create_car_wash(payload: CarWashCreate, db: Db, user: OwnerUser) -> CarWash:
    if await db.get(Company, payload.company_id) is None:
        raise HTTPException(status_code=404, detail="Company not found")
    company_ids = await _company_ids_for_user(db, user)
    if company_ids is not None and payload.company_id not in company_ids:
        raise HTTPException(status_code=403, detail="Company access denied")
    wash = CarWash(**payload.model_dump())
    db.add(wash)
    await db.commit()
    await db.refresh(wash)
    return wash


@router.post(
    "/car-washes/{car_wash_id}/stations",
    response_model=StationResponse,
    status_code=201,
)
async def create_station(
    car_wash_id: UUID,
    payload: StationCreate,
    db: Db,
    user: OwnerUser,
) -> WashStation:
    if await _get_accessible_wash(db, user, car_wash_id) is None:
        raise HTTPException(status_code=404, detail="Car wash not found")
    station = WashStation(car_wash_id=car_wash_id, **payload.model_dump())
    db.add(station)
    try:
        await db.commit()
    except Exception as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Station number already exists") from exc
    await db.refresh(station)
    return station


@router.post("/stations/{station_id}/qr", status_code=201)
async def issue_qr(
    station_id: UUID,
    db: Db,
    user: OwnerUser,
) -> dict[str, str | int]:
    station = await _get_accessible_station(db, user, station_id)
    if station is None:
        raise HTTPException(status_code=404, detail="Station not found")
    await db.execute(
        StationQrCode.__table__
        .update()
        .where(StationQrCode.station_id == station_id)
        .values(is_active=False, revoked_at=datetime.now(UTC))
    )
    qr = StationQrCode(station_id=station_id)
    db.add(qr)
    await db.commit()
    await db.refresh(qr)
    return {"token": qr.public_token, "version": qr.version, "url": f"https://app.allwashing.by/q/{qr.public_token}"}


@router.post(
    "/car-washes/{car_wash_id}/tariffs",
    response_model=TariffVersionResponse,
    status_code=201,
)
async def create_tariff(
    car_wash_id: UUID,
    payload: TariffVersionCreate,
    db: Db,
    user: OwnerUser,
) -> TariffVersionResponse:
    wash = await _get_accessible_wash(db, user, car_wash_id)
    if wash is None:
        raise HTTPException(status_code=404, detail="Car wash not found")
    plan = await db.scalar(
        select(TariffPlan).where(TariffPlan.car_wash_id == car_wash_id).limit(1)
    )
    if plan is None:
        plan = TariffPlan(car_wash_id=car_wash_id, name=payload.name)
        db.add(plan)
        await db.flush()
    latest_version = await db.scalar(
        select(func.coalesce(func.max(TariffVersion.version), 0)).where(
            TariffVersion.tariff_plan_id == plan.id
        )
    )
    next_version = (latest_version or 0) + 1
    version = TariffVersion(
        tariff_plan_id=plan.id,
        version=next_version,
        status=TariffVersionStatus.PUBLISHED,
        effective_from=datetime.now(UTC),
    )
    db.add(version)
    await db.flush()
    response_rates: list[TariffRateResponse] = []
    for item in payload.rates:
        program = await db.scalar(
            select(WashProgram).where(
                WashProgram.car_wash_id == car_wash_id,
                WashProgram.code == item.code,
            )
        )
        if program is None:
            program = WashProgram(
                car_wash_id=car_wash_id,
                code=item.code,
                name=item.name,
                controller_program_id=item.controller_program_id,
            )
            db.add(program)
            await db.flush()
        else:
            program.name = item.name
            program.controller_program_id = item.controller_program_id
        rate = TariffRate(
            tariff_version_id=version.id,
            program_id=program.id,
            price_minor_per_minute=item.price_minor_per_minute,
            billing_interval_ms=1000,
        )
        db.add(rate)
        response_rates.append(
            TariffRateResponse(
                program_id=program.id,
                program_code=program.code,
                program_name=program.name,
                price_minor_per_minute=rate.price_minor_per_minute,
                billing_interval_ms=rate.billing_interval_ms,
            )
        )
    await db.execute(
        WashStation.__table__
        .update()
        .where(WashStation.car_wash_id == car_wash_id)
        .values(active_tariff_version_id=version.id)
    )
    await db.commit()
    return TariffVersionResponse(
        id=version.id,
        version=version.version,
        status=version.status.value,
        effective_from=version.effective_from,
        rates=response_rates,
    )
