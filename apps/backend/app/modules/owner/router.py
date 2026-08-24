from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, update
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
from app.modules.payments.models import PaymentStatus, PaymentTransaction
from app.modules.users.models import User, UserRole

router = APIRouter(prefix="/owner", tags=["owner"])
OwnerUser = Annotated[
    User, Depends(require_roles(UserRole.OWNER, UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN))
]
Db = Annotated[AsyncSession, Depends(get_db)]


def _is_platform(user: User) -> bool:
    return user.role in {UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN}


async def _visible_company_ids(db: AsyncSession, user: User) -> list[UUID]:
    if _is_platform(user):
        return list((await db.scalars(select(Company.id))).all())
    return list(
        (
            await db.scalars(select(CompanyUser.company_id).where(CompanyUser.user_id == user.id))
        ).all()
    )


async def _require_company(db: AsyncSession, user: User, company_id: UUID) -> Company:
    company = await db.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    if not _is_platform(user) and company_id not in await _visible_company_ids(db, user):
        raise HTTPException(status_code=403, detail="Company is outside your scope")
    return company


async def _require_wash(db: AsyncSession, user: User, car_wash_id: UUID) -> CarWash:
    wash = await db.get(CarWash, car_wash_id)
    if wash is None:
        raise HTTPException(status_code=404, detail="Car wash not found")
    if wash.company_id is None:
        raise HTTPException(status_code=409, detail="Car wash has no company")
    await _require_company(db, user, wash.company_id)
    return wash


@router.get("/companies", response_model=list[CompanyResponse])
async def list_companies(db: Db, user: OwnerUser) -> list[Company]:
    company_ids = await _visible_company_ids(db, user)
    if not company_ids:
        return []
    return list(
        (
            await db.scalars(
                select(Company).where(Company.id.in_(company_ids)).order_by(Company.name)
            )
        ).all()
    )


@router.get("/dashboard", response_model=OwnerDashboardResponse)
async def dashboard(db: Db, user: OwnerUser) -> OwnerDashboardResponse:
    company_ids = await _visible_company_ids(db, user)
    if not company_ids:
        return OwnerDashboardResponse(
            car_washes_count=0,
            stations_count=0,
            available_stations_count=0,
            gmv_minor=0,
            errors_count=0,
        )
    wash_ids = select(CarWash.id).where(CarWash.company_id.in_(company_ids))
    return OwnerDashboardResponse(
        car_washes_count=int(
            await db.scalar(
                select(func.count()).select_from(CarWash).where(CarWash.company_id.in_(company_ids))
            )
            or 0
        ),
        stations_count=int(
            await db.scalar(
                select(func.count())
                .select_from(WashStation)
                .where(WashStation.car_wash_id.in_(wash_ids))
            )
            or 0
        ),
        available_stations_count=int(
            await db.scalar(
                select(func.count())
                .select_from(WashStation)
                .where(WashStation.car_wash_id.in_(wash_ids), WashStation.status == "AVAILABLE")
            )
            or 0
        ),
        gmv_minor=int(
            await db.scalar(
                select(func.coalesce(func.sum(PaymentTransaction.amount_minor), 0)).where(
                    PaymentTransaction.company_id.in_(company_ids),
                    PaymentTransaction.status.in_(
                        [PaymentStatus.PAID, PaymentStatus.PARTIALLY_REFUNDED]
                    ),
                )
            )
            or 0
        ),
        errors_count=int(
            await db.scalar(
                select(func.count())
                .select_from(PaymentTransaction)
                .where(
                    PaymentTransaction.company_id.in_(company_ids),
                    PaymentTransaction.status.in_(
                        [PaymentStatus.FAILED, PaymentStatus.MANUAL_REVIEW]
                    ),
                )
            )
            or 0
        ),
    )


@router.get("/car-washes", response_model=list[OwnerCarWashOverview])
async def list_car_washes(db: Db, user: OwnerUser) -> list[OwnerCarWashOverview]:
    company_ids = await _visible_company_ids(db, user)
    if not company_ids:
        return []
    washes = list(
        (
            await db.scalars(
                select(CarWash)
                .where(CarWash.company_id.in_(company_ids))
                .options(
                    selectinload(CarWash.stations),
                    selectinload(CarWash.tariff_plans)
                    .selectinload(TariffPlan.versions)
                    .selectinload(TariffVersion.rates)
                    .selectinload(TariffRate.program),
                )
                .order_by(CarWash.name)
            )
        ).all()
    )
    result: list[OwnerCarWashOverview] = []
    for wash in washes:
        versions = [version for plan in wash.tariff_plans for version in plan.versions]
        published = sorted(
            (version for version in versions if version.status == TariffVersionStatus.PUBLISHED),
            key=lambda version: (version.effective_from or version.created_at, version.version),
            reverse=True,
        )
        tariff = published[0] if published else None
        tariff_response = None
        if tariff is not None:
            tariff_response = TariffVersionResponse(
                id=tariff.id,
                version=tariff.version,
                status=tariff.status.value,
                effective_from=tariff.effective_from,
                rates=[
                    TariffRateResponse(
                        program_id=rate.program_id,
                        program_code=rate.program.code,
                        program_name=rate.program.name,
                        price_minor_per_minute=rate.price_minor_per_minute,
                        billing_interval_ms=rate.billing_interval_ms,
                    )
                    for rate in tariff.rates
                ],
            )
        result.append(
            OwnerCarWashOverview(
                car_wash=CarWashResponse.model_validate(wash),
                stations=[StationResponse.model_validate(station) for station in wash.stations],
                tariff=tariff_response,
            )
        )
    return result


@router.post("/companies", response_model=CompanyResponse, status_code=201)
async def create_company(payload: CompanyCreate, db: Db, user: OwnerUser) -> Company:
    company = Company(**payload.model_dump(), status=CompanyStatus.ACTIVE)
    db.add(company)
    await db.flush()
    if not _is_platform(user):
        db.add(CompanyUser(company_id=company.id, user_id=user.id, role="OWNER"))
    await db.commit()
    await db.refresh(company)
    return company


@router.post("/car-washes", response_model=CarWashResponse, status_code=201)
async def create_car_wash(payload: CarWashCreate, db: Db, user: OwnerUser) -> CarWash:
    await _require_company(db, user, payload.company_id)
    wash = CarWash(**payload.model_dump())
    db.add(wash)
    await db.commit()
    await db.refresh(wash)
    return wash


@router.post("/car-washes/{car_wash_id}/stations", response_model=StationResponse, status_code=201)
async def create_station(
    car_wash_id: UUID, payload: StationCreate, db: Db, user: OwnerUser
) -> WashStation:
    await _require_wash(db, user, car_wash_id)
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
async def issue_qr(station_id: UUID, db: Db, user: OwnerUser) -> dict[str, str | int]:
    station = await db.get(WashStation, station_id)
    if station is None:
        raise HTTPException(status_code=404, detail="Station not found")
    await _require_wash(db, user, station.car_wash_id)
    await db.execute(
        update(StationQrCode)
        .where(StationQrCode.station_id == station_id)
        .values(is_active=False, revoked_at=datetime.now(UTC))
    )
    qr = StationQrCode(station_id=station_id)
    db.add(qr)
    await db.commit()
    await db.refresh(qr)
    return {
        "token": qr.public_token,
        "version": qr.version,
        "url": f"https://app.allwashing.by/q/{qr.public_token}",
    }


@router.post(
    "/car-washes/{car_wash_id}/tariffs", response_model=TariffVersionResponse, status_code=201
)
async def create_tariff(
    car_wash_id: UUID, payload: TariffVersionCreate, db: Db, user: OwnerUser
) -> TariffVersionResponse:
    await _require_wash(db, user, car_wash_id)
    plan = await db.scalar(select(TariffPlan).where(TariffPlan.car_wash_id == car_wash_id).limit(1))
    if plan is None:
        plan = TariffPlan(car_wash_id=car_wash_id, name=payload.name)
        db.add(plan)
        await db.flush()
    next_version = (
        int(
            await db.scalar(
                select(func.coalesce(func.max(TariffVersion.version), 0)).where(
                    TariffVersion.tariff_plan_id == plan.id
                )
            )
            or 0
        )
        + 1
    )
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
                WashProgram.car_wash_id == car_wash_id, WashProgram.code == item.code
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
        update(WashStation)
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
