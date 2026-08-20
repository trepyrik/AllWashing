from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.security import create_password_hash, decode_token
from app.db.base import Base
from app.modules.auth.service import login_with_password, request_code, verify_code
from app.modules.car_washes.models import (
    CarWash,
    Company,
    CompanyUser,
    StationStatus,
    TariffPlan,
    TariffRate,
    TariffVersion,
    TariffVersionStatus,
    WashProgram,
    WashStation,
)
from app.modules.car_washes.schemas import ProgramRateInput, TariffVersionCreate
from app.modules.owner.router import (
    create_tariff,
    get_dashboard,
    list_car_washes,
    list_companies,
)
from app.modules.users.models import User, UserRole


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def setex(self, key: str, _: int, value: str) -> None:
        self.values[key] = value

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def delete(self, key: str) -> None:
        self.values.pop(key, None)


@pytest.fixture
async def db() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_dashboard_and_car_wash_overview(db: AsyncSession) -> None:
    owner = User(phone="+375291234567", role=UserRole.OWNER)
    other_owner = User(phone="+375291234568", role=UserRole.OWNER)
    company = Company(name="Test Company")
    other_company = Company(name="Other Company")
    db.add_all([owner, other_owner, company, other_company])
    await db.flush()
    db.add(CompanyUser(company_id=company.id, user_id=owner.id, role="OWNER"))

    wash = CarWash(
        company_id=company.id,
        name="Test Wash",
        city="Минск",
        address="Тестовая, 1",
        latitude=53.9,
        longitude=27.55,
        is_open_24_7=True,
        minimum_price_minor=500,
    )
    other_wash = CarWash(
        company_id=other_company.id,
        name="Other Wash",
        city="Минск",
        address="Чужая, 2",
        latitude=53.91,
        longitude=27.56,
    )
    db.add_all([wash, other_wash])
    await db.flush()

    plan = TariffPlan(car_wash_id=wash.id, name="Основной тариф")
    db.add(plan)
    await db.flush()
    version = TariffVersion(
        tariff_plan_id=plan.id,
        version=1,
        status=TariffVersionStatus.PUBLISHED,
        effective_from=datetime.now(UTC),
    )
    db.add(version)
    await db.flush()
    program = WashProgram(car_wash_id=wash.id, code="WATER", name="Вода")
    db.add(program)
    await db.flush()
    db.add(
        TariffRate(
            tariff_version_id=version.id,
            program_id=program.id,
            price_minor_per_minute=180,
        )
    )
    db.add_all(
        [
            WashStation(
                car_wash_id=wash.id,
                number=1,
                name="Пост 1",
                status=StationStatus.AVAILABLE,
                active_tariff_version_id=version.id,
            ),
            WashStation(
                car_wash_id=wash.id,
                number=2,
                name="Пост 2",
                status=StationStatus.BUSY,
                active_tariff_version_id=version.id,
            ),
        ]
    )
    await db.commit()

    dashboard = await get_dashboard(db, owner)
    washes = await list_car_washes(db, owner)
    companies = await list_companies(db, owner)

    assert dashboard.car_washes_count == 1
    assert dashboard.stations_count == 2
    assert dashboard.available_stations_count == 1
    assert len(washes) == 1
    assert [station.number for station in washes[0].stations] == [1, 2]
    assert washes[0].tariff is not None
    assert washes[0].tariff.rates[0].program_name == "Вода"
    assert [item.id for item in companies] == [company.id]


@pytest.mark.asyncio
async def test_demo_owner_can_receive_tokens(db: AsyncSession) -> None:
    owner = User(phone="+375291234567", role=UserRole.OWNER)
    db.add(owner)
    await db.commit()

    redis = FakeRedis()
    await request_code(redis, owner.phone)  # type: ignore[arg-type]
    tokens = await verify_code(db, redis, owner.phone, "000000")  # type: ignore[arg-type]

    assert decode_token(tokens.access_token, expected_type="access") == owner.id


@pytest.mark.asyncio
async def test_demo_owner_can_login_with_password(db: AsyncSession) -> None:
    owner = User(
        phone="+375291234567",
        username="admin",
        password_hash=create_password_hash("AllWashing123!"),
        role=UserRole.OWNER,
    )
    db.add(owner)
    await db.commit()

    tokens = await login_with_password(db, "Admin", "AllWashing123!")
    assert decode_token(tokens.access_token, expected_type="access") == owner.id

    with pytest.raises(HTTPException) as error:
        await login_with_password(db, "admin", "wrong-password")
    assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_create_tariff_returns_default_billing_interval(
    db: AsyncSession,
) -> None:
    owner = User(phone="+375291234567", role=UserRole.OWNER)
    company = Company(name="Tariff Company")
    db.add_all([owner, company])
    await db.flush()
    db.add(CompanyUser(company_id=company.id, user_id=owner.id, role="OWNER"))
    wash = CarWash(
        company_id=company.id,
        name="Tariff Wash",
        city="Минск",
        address="Тарифная, 1",
        latitude=53.9,
        longitude=27.55,
    )
    db.add(wash)
    await db.commit()

    response = await create_tariff(
        wash.id,
        TariffVersionCreate(
            name="Основной тариф",
            rates=[
                ProgramRateInput(
                    code="WATER",
                    name="Вода",
                    price_minor_per_minute=180,
                )
            ],
        ),
        db,
        owner,
    )

    assert response.version == 1
    assert response.rates[0].billing_interval_ms == 1000
