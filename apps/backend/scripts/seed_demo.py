import asyncio
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import SessionFactory
from app.core.security import create_password_hash, verify_password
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
from app.modules.users.models import User, UserRole

DEMO_OWNER_PHONE = "+375291234567"
DEMO_WASH_NAME = "AllWashing Demo Minsk"


async def ensure_demo_owner(session: AsyncSession, company: Company) -> User:
    settings = get_settings()
    username = settings.demo_owner_username.strip().lower()
    owner = await session.scalar(select(User).where(User.phone == DEMO_OWNER_PHONE))
    if owner is None:
        owner = User(
            phone=DEMO_OWNER_PHONE,
            username=username,
            password_hash=create_password_hash(settings.demo_owner_password),
            role=UserRole.OWNER,
        )
        session.add(owner)
    else:
        owner.username = username
        if owner.password_hash is None or not verify_password(
            settings.demo_owner_password,
            owner.password_hash,
        ):
            owner.password_hash = create_password_hash(settings.demo_owner_password)
        owner.role = UserRole.OWNER
        owner.is_active = True
    await session.flush()

    membership = await session.scalar(
        select(CompanyUser).where(
            CompanyUser.company_id == company.id,
            CompanyUser.user_id == owner.id,
        )
    )
    if membership is None:
        session.add(CompanyUser(company_id=company.id, user_id=owner.id, role="OWNER"))
    return owner


async def create_demo_wash(
    session: AsyncSession,
) -> tuple[CarWash, Company, list[tuple[int, str]]]:
    company = Company(name="AllWashing Demo Partner", status=CompanyStatus.ACTIVE)
    wash = CarWash(
        company=company,
        name=DEMO_WASH_NAME,
        city="Минск",
        address="проспект Независимости, 1",
        latitude=53.9006,
        longitude=27.5590,
        is_open_24_7=True,
        minimum_price_minor=500,
    )
    stations = [WashStation(number=index, name=f"Пост {index}") for index in range(1, 5)]
    wash.stations = stations
    plan = TariffPlan(name="Основной тариф")
    wash.tariff_plans = [plan]
    version = TariffVersion(
        version=1,
        status=TariffVersionStatus.PUBLISHED,
        effective_from=datetime.now(UTC),
    )
    plan.versions = [version]
    programs = [
        WashProgram(car_wash_id=wash.id, code="WATER", name="Вода"),
        WashProgram(car_wash_id=wash.id, code="FOAM", name="Активная пена"),
        WashProgram(car_wash_id=wash.id, code="WAX", name="Воск"),
        WashProgram(car_wash_id=wash.id, code="OSMOSIS", name="Осмос"),
    ]
    session.add(wash)
    await session.flush()
    for program in programs:
        program.car_wash_id = wash.id
        session.add(program)
    await session.flush()

    prices = {"WATER": 180, "FOAM": 240, "WAX": 210, "OSMOSIS": 190}
    session.add_all(
        [
            TariffRate(
                tariff_version_id=version.id,
                program_id=program.id,
                price_minor_per_minute=prices[program.code],
            )
            for program in programs
        ]
    )
    await session.flush()

    qr_codes: list[tuple[int, StationQrCode]] = []
    for station in stations:
        station.active_tariff_version_id = version.id
        qr_code = StationQrCode(station_id=station.id)
        session.add(qr_code)
        qr_codes.append((station.number, qr_code))
    await session.flush()
    return wash, company, [
        (station_number, qr_code.public_token)
        for station_number, qr_code in qr_codes
    ]


async def main() -> None:
    async with SessionFactory() as session:
        existing = await session.scalar(
            select(CarWash).where(CarWash.name == DEMO_WASH_NAME)
        )
        if existing is None:
            wash, company, station_qr_codes = await create_demo_wash(session)
            created = True
        else:
            wash = existing
            company = (
                await session.get(Company, wash.company_id)
                if wash.company_id is not None
                else None
            )
            if company is None:
                company = Company(
                    name="AllWashing Demo Partner",
                    status=CompanyStatus.ACTIVE,
                )
                session.add(company)
                await session.flush()
                wash.company_id = company.id
            station_qr_codes = list(
                (
                    await session.execute(
                        select(WashStation.number, StationQrCode.public_token)
                        .join(StationQrCode, StationQrCode.station_id == WashStation.id)
                        .where(
                            WashStation.car_wash_id == wash.id,
                            StationQrCode.is_active.is_(True),
                        )
                        .order_by(WashStation.number)
                    )
                ).all()
            )
            created = False

        await ensure_demo_owner(session, company)
        await session.commit()
        action = "Created" if created else "Updated"
        settings = get_settings()
        print(f"{action} demo car wash: {wash.id}")
        print(f"Demo owner username: {settings.demo_owner_username}")
        print(f"Demo owner password: {settings.demo_owner_password}")
        for station_number, public_token in station_qr_codes:
            print(f"Station {station_number} QR: {public_token}")


if __name__ == "__main__":
    asyncio.run(main())
