from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.authorization import require_roles
from app.core.database import get_db
from app.modules.audit.service import add_audit
from app.modules.car_washes.models import (
    CarWash,
    Company,
    CompanyStatus,
    CompanyUser,
    ModerationRequestStatus,
    StationQrCode,
    TariffPlan,
    TariffRate,
    TariffVersion,
    TariffVersionStatus,
    WashLifecycleStatus,
    WashModerationRequest,
    WashProgram,
    WashStation,
)
from app.modules.car_washes.schemas import (
    CarWashCreate,
    CarWashResponse,
    CarWashUpdate,
    CompanyCreate,
    CompanyResponse,
    EquipmentUpdate,
    ModerationResponse,
    ModerationReview,
    ModerationSubmit,
    OwnerCarWashOverview,
    OwnerDashboardResponse,
    StationCreate,
    StationResponse,
    StationUpdate,
    TariffRateResponse,
    TariffVersionCreate,
    TariffVersionResponse,
)
from app.modules.equipment.gateway_router import (
    EquipmentOperationalResponse,
    list_operational_equipment,
)
from app.modules.payments.models import PaymentStatus, PaymentTransaction
from app.modules.users.models import User, UserRole

router = APIRouter(prefix="/owner", tags=["owner"])
admin_router = APIRouter(prefix="/admin/owner", tags=["admin-owner"])
OwnerUser = Annotated[
    User,
    Depends(
        require_roles(
            UserRole.OWNER,
            UserRole.MANAGER,
            UserRole.PLATFORM_ADMIN,
            UserRole.SUPER_ADMIN,
        )
    ),
]
AdminUser = Annotated[User, Depends(require_roles(UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN))]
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


@router.get("/equipment", response_model=list[EquipmentOperationalResponse])
async def equipment_status(db: Db, user: OwnerUser) -> list[EquipmentOperationalResponse]:
    return await list_operational_equipment(db, company_ids=await _visible_company_ids(db, user))


@admin_router.get("/equipment", response_model=list[EquipmentOperationalResponse])
async def admin_equipment_status(db: Db, user: AdminUser) -> list[EquipmentOperationalResponse]:
    return await list_operational_equipment(db)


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
    add_audit(
        db,
        event_type="owner.company.created",
        entity_type="company",
        entity_id=company.id,
        actor_user_id=user.id,
    )
    await db.commit()
    await db.refresh(company)
    return company


@router.post("/car-washes", response_model=CarWashResponse, status_code=201)
async def create_car_wash(payload: CarWashCreate, db: Db, user: OwnerUser) -> CarWash:
    await _require_company(db, user, payload.company_id)
    wash = CarWash(
        **payload.model_dump(),
        is_active=False,
        is_integrated=True,
        lifecycle_status=WashLifecycleStatus.DRAFT,
    )
    db.add(wash)
    await db.flush()
    add_audit(
        db,
        event_type="owner.wash.created",
        entity_type="car_wash",
        entity_id=wash.id,
        actor_user_id=user.id,
    )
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


@router.patch("/car-washes/{car_wash_id}", response_model=CarWashResponse)
async def update_car_wash(
    car_wash_id: UUID, payload: CarWashUpdate, db: Db, user: OwnerUser
) -> CarWash:
    wash = await _require_wash(db, user, car_wash_id)
    if wash.lifecycle_status == WashLifecycleStatus.ACTIVE:
        raise HTTPException(status_code=409, detail="Active car washes require a new review")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(wash, field, value)
    await db.commit()
    await db.refresh(wash)
    return wash


@router.patch("/stations/{station_id}", response_model=StationResponse)
async def update_station(
    station_id: UUID, payload: StationUpdate, db: Db, user: OwnerUser
) -> WashStation:
    station = await db.get(WashStation, station_id)
    if station is None:
        raise HTTPException(status_code=404, detail="Station not found")
    wash = await _require_wash(db, user, station.car_wash_id)
    if wash.lifecycle_status == WashLifecycleStatus.ACTIVE:
        raise HTTPException(status_code=409, detail="Active car washes require a new review")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(station, field, value)
    await db.commit()
    await db.refresh(station)
    return station


@router.patch("/stations/{station_id}/equipment", response_model=StationResponse)
async def update_equipment(
    station_id: UUID, payload: EquipmentUpdate, db: Db, user: OwnerUser
) -> WashStation:
    station = await db.get(WashStation, station_id)
    if station is None:
        raise HTTPException(status_code=404, detail="Station not found")
    await _require_wash(db, user, station.car_wash_id)
    station.equipment_status = payload.status
    station.equipment_config = payload.config
    station.last_seen_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(station)
    return station


@router.post(
    "/car-washes/{car_wash_id}/submit",
    response_model=ModerationResponse,
    status_code=201,
)
async def submit_car_wash(
    car_wash_id: UUID, payload: ModerationSubmit, db: Db, user: OwnerUser
) -> WashModerationRequest:
    wash = await _require_wash(db, user, car_wash_id)
    if wash.lifecycle_status == WashLifecycleStatus.ACTIVE:
        raise HTTPException(status_code=409, detail="Car wash is already active")
    if wash.lifecycle_status == WashLifecycleStatus.PENDING_REVIEW:
        raise HTTPException(status_code=409, detail="Car wash already has a pending review")
    if wash.company_id is None:
        raise HTTPException(status_code=409, detail="Car wash has no company")
    request = WashModerationRequest(
        car_wash_id=wash.id,
        company_id=wash.company_id,
        submitted_by_user_id=user.id,
        request_type="CREATE",
        status=ModerationRequestStatus.PENDING,
        note=payload.note,
    )
    wash.lifecycle_status = WashLifecycleStatus.PENDING_REVIEW
    wash.is_active = False
    db.add(request)
    try:
        await db.flush()
        add_audit(
            db,
            event_type="owner.wash.submitted",
            entity_type="wash_moderation_request",
            entity_id=request.id,
            actor_user_id=user.id,
            data={"car_wash_id": str(wash.id), "request_type": "CREATE"},
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=409, detail="Car wash already has a moderation request"
        ) from exc
    await db.refresh(request)
    return request


@router.get("/catalog", response_model=list[CarWashResponse])
async def list_catalog(db: Db, user: OwnerUser) -> list[CarWash]:
    del user
    return list(
        (
            await db.scalars(
                select(CarWash)
                .where(CarWash.is_active.is_(True), CarWash.is_integrated.is_(False))
                .order_by(CarWash.city, CarWash.name)
            )
        ).all()
    )


@router.post(
    "/catalog/{car_wash_id}/claim",
    response_model=ModerationResponse,
    status_code=201,
)
async def claim_catalog_wash(
    car_wash_id: UUID,
    payload: ModerationSubmit,
    db: Db,
    user: OwnerUser,
) -> WashModerationRequest:
    wash = await db.get(CarWash, car_wash_id)
    if wash is None or not wash.is_active:
        raise HTTPException(status_code=404, detail="Catalog car wash not found")
    if wash.is_integrated:
        raise HTTPException(status_code=409, detail="Car wash is already integrated")
    if wash.external_source and wash.external_source.lower() not in {"osm", "openstreetmap"}:
        raise HTTPException(status_code=409, detail="Only OSM catalog objects can be claimed")
    company_ids = await _visible_company_ids(db, user)
    if not company_ids:
        raise HTTPException(status_code=409, detail="Create a company before claiming a car wash")
    company_id = payload.company_id or company_ids[0]
    if company_id not in company_ids:
        raise HTTPException(status_code=403, detail="Company is outside your scope")
    duplicate = await db.scalar(
        select(CarWash.id).where(
            CarWash.company_id == company_id,
            func.lower(CarWash.city) == wash.city.lower(),
            func.lower(CarWash.address) == wash.address.lower(),
            CarWash.is_integrated.is_(True),
        )
    )
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="Company already has this car wash")
    request = WashModerationRequest(
        car_wash_id=wash.id,
        company_id=company_id,
        submitted_by_user_id=user.id,
        request_type="OSM_CLAIM",
        status=ModerationRequestStatus.PENDING,
        note=payload.note,
    )
    db.add(request)
    try:
        await db.flush()
        add_audit(
            db,
            event_type="owner.wash.claim_submitted",
            entity_type="wash_moderation_request",
            entity_id=request.id,
            actor_user_id=user.id,
            data={"car_wash_id": str(wash.id), "request_type": "OSM_CLAIM"},
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        detail = "Car wash already has a pending claim"
        error = HTTPException(status_code=409, detail=detail)
        raise error from exc
    await db.refresh(request)
    return request


@router.get("/moderation", response_model=list[ModerationResponse])
async def list_owner_moderation(db: Db, user: OwnerUser) -> list[WashModerationRequest]:
    company_ids = await _visible_company_ids(db, user)
    if not company_ids:
        return []
    return list(
        (
            await db.scalars(
                select(WashModerationRequest)
                .where(WashModerationRequest.company_id.in_(company_ids))
                .order_by(WashModerationRequest.created_at.desc())
            )
        ).all()
    )


async def _review_moderation(
    request_id: UUID,
    payload: ModerationReview,
    db: AsyncSession,
    user: User,
    decision: ModerationRequestStatus,
) -> WashModerationRequest:
    request = await db.get(WashModerationRequest, request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="Moderation request not found")
    if request.status != ModerationRequestStatus.PENDING:
        raise HTTPException(status_code=409, detail="Moderation request is already reviewed")
    wash = await db.get(CarWash, request.car_wash_id)
    if wash is None:
        raise HTTPException(status_code=404, detail="Car wash not found")
    existing_approved = None
    if decision == ModerationRequestStatus.APPROVED:
        existing_approved = await db.scalar(
            select(WashModerationRequest).where(
                WashModerationRequest.car_wash_id == request.car_wash_id,
                WashModerationRequest.request_type == request.request_type,
                WashModerationRequest.status == ModerationRequestStatus.APPROVED,
                WashModerationRequest.id != request.id,
            )
        )
        if existing_approved is not None:
            request.status = ModerationRequestStatus.REJECTED
            request.reviewed_by_user_id = user.id
            request.review_note = payload.note or "Superseded by an existing approved request"
            request.reviewed_at = datetime.now(UTC)
            wash.company_id = existing_approved.company_id
            wash.is_integrated = True
            wash.is_active = True
            wash.lifecycle_status = WashLifecycleStatus.ACTIVE
            add_audit(
                db,
                event_type="admin.wash.approval_reconciled",
                entity_type="wash_moderation_request",
                entity_id=request.id,
                actor_user_id=user.id,
                data={"car_wash_id": str(wash.id), "request_type": request.request_type},
            )
            await db.commit()
            await db.refresh(existing_approved)
            return existing_approved
    request.status = decision
    request.reviewed_by_user_id = user.id
    request.review_note = payload.note
    request.reviewed_at = datetime.now(UTC)
    if decision == ModerationRequestStatus.APPROVED:
        wash.company_id = request.company_id
        wash.is_integrated = True
        wash.is_active = True
        wash.lifecycle_status = WashLifecycleStatus.ACTIVE
    elif request.request_type == "CREATE":
        wash.is_active = False
        wash.lifecycle_status = WashLifecycleStatus.REJECTED
    add_audit(
        db,
        event_type=f"admin.wash.{decision.value.lower()}",
        entity_type="wash_moderation_request",
        entity_id=request.id,
        actor_user_id=user.id,
        data={"car_wash_id": str(wash.id), "request_type": request.request_type},
    )
    await db.commit()
    await db.refresh(request)
    return request


@admin_router.get("/moderation", response_model=list[ModerationResponse])
@admin_router.get("/claims", response_model=list[ModerationResponse])
async def admin_moderation_queue(db: Db, user: AdminUser) -> list[WashModerationRequest]:
    del user
    return list(
        (
            await db.scalars(
                select(WashModerationRequest)
                .where(WashModerationRequest.status == ModerationRequestStatus.PENDING)
                .order_by(WashModerationRequest.created_at)
            )
        ).all()
    )


@admin_router.post("/moderation/{request_id}/approve", response_model=ModerationResponse)
@admin_router.post("/claims/{request_id}/approve", response_model=ModerationResponse)
async def admin_approve_moderation(
    request_id: UUID, payload: ModerationReview, db: Db, user: AdminUser
) -> WashModerationRequest:
    return await _review_moderation(request_id, payload, db, user, ModerationRequestStatus.APPROVED)


@admin_router.post("/moderation/{request_id}/reject", response_model=ModerationResponse)
@admin_router.post("/claims/{request_id}/reject", response_model=ModerationResponse)
async def admin_reject_moderation(
    request_id: UUID, payload: ModerationReview, db: Db, user: AdminUser
) -> WashModerationRequest:
    return await _review_moderation(request_id, payload, db, user, ModerationRequestStatus.REJECTED)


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
                billing_interval_ms=rate.billing_interval_ms or 1000,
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
