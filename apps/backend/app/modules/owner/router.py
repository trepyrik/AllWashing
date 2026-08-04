from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_roles
from app.core.database import get_db
from app.modules.car_washes.models import (
    CarWash,
    Company,
    CompanyStatus,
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
    StationCreate,
    StationResponse,
    TariffRateResponse,
    TariffVersionCreate,
    TariffVersionResponse,
)
from app.modules.users.models import User, UserRole

router = APIRouter(prefix="/owner", tags=["owner"])
OwnerUser = Annotated[
    User, Depends(require_roles(UserRole.OWNER, UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN))
]
Db = Annotated[AsyncSession, Depends(get_db)]


@router.post("/companies", response_model=CompanyResponse, status_code=201)
async def create_company(payload: CompanyCreate, db: Db, _: OwnerUser) -> Company:
    company = Company(**payload.model_dump(), status=CompanyStatus.ACTIVE)
    db.add(company)
    await db.commit()
    await db.refresh(company)
    return company


@router.post("/car-washes", response_model=CarWashResponse, status_code=201)
async def create_car_wash(payload: CarWashCreate, db: Db, _: OwnerUser) -> CarWash:
    if await db.get(Company, payload.company_id) is None:
        raise HTTPException(status_code=404, detail="Company not found")
    wash = CarWash(**payload.model_dump())
    db.add(wash)
    await db.commit()
    await db.refresh(wash)
    return wash


@router.post("/car-washes/{car_wash_id}/stations", response_model=StationResponse, status_code=201)
async def create_station(
    car_wash_id: UUID, payload: StationCreate, db: Db, _: OwnerUser
) -> WashStation:
    if await db.get(CarWash, car_wash_id) is None:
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
async def issue_qr(station_id: UUID, db: Db, _: OwnerUser) -> dict[str, str | int]:
    station = await db.get(WashStation, station_id)
    if station is None:
        raise HTTPException(status_code=404, detail="Station not found")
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
    car_wash_id: UUID, payload: TariffVersionCreate, db: Db, _: OwnerUser
) -> TariffVersionResponse:
    wash = await db.get(CarWash, car_wash_id)
    if wash is None:
        raise HTTPException(status_code=404, detail="Car wash not found")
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
