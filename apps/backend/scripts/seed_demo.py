"""Explicit, additive development seed. Run manually; never runs at startup."""

import asyncio
from datetime import UTC, datetime

from sqlalchemy import or_, select, update

import app.db.models  # noqa: F401
from app.core.config import AppEnvironment, get_settings
from app.core.database import SessionFactory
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
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.subscriptions.models import (
    SubscriptionPlan,
    SubscriptionPlanCarWash,
    SubscriptionPlanCode,
)
from app.modules.users.models import User, UserRole

DEMO_ADMIN_PHONE = "+375291111111"
DEMO_OWNER_PHONE = "+375292222222"
DEMO_EXTERNAL_SOURCE = "allwashing-dev"
DEMO_EXTERNAL_TYPE = "demo"

WASHES = (
    (
        "riverside",
        "AllWashing Demo Riverside",
        "Демо-набережная, 10",
        53.9072,
        27.5481,
        SubscriptionPlanCode.FREE,
    ),
    (
        "university",
        "AllWashing Demo University",
        "Демо-университет, 24",
        53.8932,
        27.5478,
        SubscriptionPlanCode.PLUS,
    ),
    (
        "ring",
        "AllWashing Demo Ring",
        "Демо-кольцевая, 3",
        53.9270,
        27.6130,
        SubscriptionPlanCode.MAX,
    ),
    (
        "victory-park",
        "AllWashing Demo Victory Park",
        "Демо-парк, 18",
        53.9218,
        27.5327,
        SubscriptionPlanCode.FREE,
    ),
    (
        "business-district",
        "AllWashing Demo Business District",
        "Демо-деловая, 7",
        53.8898,
        27.5765,
        SubscriptionPlanCode.PLUS,
    ),
    (
        "airport-road",
        "AllWashing Demo Airport Road",
        "Демо-аэропорт, 42",
        53.9344,
        27.6812,
        SubscriptionPlanCode.MAX,
    ),
)


async def add_osm_claim_fixture(session) -> CarWash:
    existing = await session.scalar(
        select(CarWash).where(
            CarWash.external_source == "osm",
            CarWash.external_type == "node",
            CarWash.external_id == "owner-portal-demo-node",
        )
    )
    if existing is not None:
        existing.is_active = True
        existing.is_integrated = False
        return existing
    wash = CarWash(
        name="OSM Owner Portal Demo",
        city="Минск",
        address="Демо OSM, 12",
        latitude=53.914,
        longitude=27.586,
        is_active=True,
        is_integrated=False,
        external_source="osm",
        external_type="node",
        external_id="owner-portal-demo-node",
        source_name="OSM Owner Portal Demo",
        opening_hours="08:00–22:00",
    )
    session.add(wash)
    await session.flush()
    return wash


async def add_wash(session, company: Company, spec) -> CarWash:
    external_id, name, address, latitude, longitude, _ = spec
    existing = await session.scalar(
        select(CarWash).where(
            or_(
                CarWash.name == name,
                (
                    (CarWash.external_source == DEMO_EXTERNAL_SOURCE)
                    & (CarWash.external_type == DEMO_EXTERNAL_TYPE)
                    & (CarWash.external_id == external_id)
                ),
            )
        )
    )
    if existing is not None:
        existing.external_source = DEMO_EXTERNAL_SOURCE
        existing.external_type = DEMO_EXTERNAL_TYPE
        existing.external_id = external_id
        existing.is_integrated = True
        existing.is_active = True
        stations = (
            await session.scalars(
                select(WashStation)
                .where(WashStation.car_wash_id == existing.id)
                .order_by(WashStation.number)
            )
        ).all()
        await session.execute(
            update(WashStation)
            .where(WashStation.car_wash_id == existing.id)
            .values(supports_add_credit=True)
        )
        if not any(station.status == StationStatus.AVAILABLE for station in stations):
            tariff_version_id = await session.scalar(
                select(TariffVersion.id)
                .join(TariffPlan, TariffPlan.id == TariffVersion.tariff_plan_id)
                .where(
                    TariffPlan.car_wash_id == existing.id,
                    TariffVersion.status == TariffVersionStatus.PUBLISHED,
                )
                .order_by(TariffVersion.version.desc())
            )
            if tariff_version_id is not None:
                station = WashStation(
                    car_wash_id=existing.id,
                    number=max((item.number for item in stations), default=0) + 1,
                    name=f"РџРѕСЃС‚ {max((item.number for item in stations), default=0) + 1}",
                    status=StationStatus.AVAILABLE,
                    supports_add_credit=True,
                    active_tariff_version_id=tariff_version_id,
                )
                session.add(station)
                await session.flush()
                session.add(StationQrCode(station_id=station.id))
        return existing
    wash = CarWash(
        company=company,
        name=name,
        city="Минск",
        address=address,
        latitude=latitude,
        longitude=longitude,
        is_open_24_7=True,
        minimum_price_minor=500,
        external_source=DEMO_EXTERNAL_SOURCE,
        external_type=DEMO_EXTERNAL_TYPE,
        external_id=external_id,
    )
    stations = [
        WashStation(number=index, name=f"Пост {index}", supports_add_credit=True)
        for index in range(1, 4)
    ]
    wash.stations = stations
    tariff_plan = TariffPlan(name="Демонстрационный тариф")
    wash.tariff_plans = [tariff_plan]
    version = TariffVersion(
        version=1,
        status=TariffVersionStatus.PUBLISHED,
        effective_from=datetime.now(UTC),
    )
    tariff_plan.versions = [version]
    session.add(wash)
    await session.flush()
    programs = [
        WashProgram(car_wash_id=wash.id, code="WATER", name="Вода"),
        WashProgram(car_wash_id=wash.id, code="FOAM", name="Активная пена"),
        WashProgram(car_wash_id=wash.id, code="WAX", name="Воск"),
    ]
    session.add_all(programs)
    await session.flush()
    prices = {"WATER": 180, "FOAM": 240, "WAX": 210}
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
    for station in stations:
        station.active_tariff_version_id = version.id
        session.add(StationQrCode(station_id=station.id))
    return wash


async def main() -> None:
    if get_settings().env not in {AppEnvironment.DEVELOPMENT, AppEnvironment.TEST}:
        raise RuntimeError("Demo seed is allowed only in development/test")
    async with SessionFactory() as session:
        company = await session.scalar(
            select(Company).where(Company.name == "AllWashing Fictional Demo Partner")
        )
        if company is None:
            company = Company(name="AllWashing Fictional Demo Partner", status=CompanyStatus.ACTIVE)
            session.add(company)
            await session.flush()
        demo_admin = await session.scalar(select(User).where(User.phone == DEMO_ADMIN_PHONE))
        if demo_admin is None:
            demo_admin = User(phone=DEMO_ADMIN_PHONE, role=UserRole.PLATFORM_ADMIN)
            session.add(demo_admin)
        elif demo_admin.role != UserRole.PLATFORM_ADMIN:
            demo_admin.role = UserRole.PLATFORM_ADMIN
        owner_company = await session.scalar(
            select(Company).where(Company.name == "AllWashing Fictional Demo Owner")
        )
        if owner_company is None:
            owner_company = Company(
                name="AllWashing Fictional Demo Owner", status=CompanyStatus.ACTIVE
            )
            session.add(owner_company)
            await session.flush()
        demo_owner = await session.scalar(select(User).where(User.phone == DEMO_OWNER_PHONE))
        if demo_owner is None:
            demo_owner = User(phone=DEMO_OWNER_PHONE, role=UserRole.OWNER)
            session.add(demo_owner)
            await session.flush()
        elif demo_owner.role != UserRole.OWNER:
            demo_owner.role = UserRole.OWNER
        membership = await session.scalar(
            select(CompanyUser).where(
                CompanyUser.company_id == owner_company.id,
                CompanyUser.user_id == demo_owner.id,
            )
        )
        if membership is None:
            session.add(
                CompanyUser(company_id=owner_company.id, user_id=demo_owner.id, role="OWNER")
            )
        osm_fixture = await add_osm_claim_fixture(session)
        account = await session.scalar(
            select(PaymentProviderAccount).where(
                PaymentProviderAccount.company_id == company.id,
                PaymentProviderAccount.provider == "fake",
                PaymentProviderAccount.provider_mode == PaymentProviderAccountMode.SANDBOX,
                PaymentProviderAccount.is_default.is_(True),
            )
        )
        if account is None:
            account = PaymentProviderAccount(
                company_id=company.id,
                provider="fake",
                provider_mode=PaymentProviderAccountMode.SANDBOX,
                external_merchant_id="fictional_demo_merchant",
                credential_reference="fake/demo",
                status=PaymentProviderAccountStatus.ACTIVE,
                is_default=True,
                activated_at=datetime.now(UTC),
            )
            session.add(account)
            await session.flush()
        plans = {
            plan.code: plan for plan in (await session.scalars(select(SubscriptionPlan))).all()
        }
        created: list[str] = []
        for spec in WASHES:
            wash = await add_wash(session, company, spec)
            code = spec[-1]
            link = await session.scalar(
                select(SubscriptionPlanCarWash).where(
                    SubscriptionPlanCarWash.plan_id == plans[code].id,
                    SubscriptionPlanCarWash.car_wash_id == wash.id,
                )
            )
            if link is None:
                session.add(SubscriptionPlanCarWash(plan_id=plans[code].id, car_wash_id=wash.id))
            created.append(f"{wash.name}: {wash.id} ({code.value})")
        for code, price in ((SubscriptionPlanCode.PLUS, 2990), (SubscriptionPlanCode.MAX, 4990)):
            plan = plans[code]
            if plan.price_minor == 0 and plan.provider_account_id is None:
                plan.price_minor = price
                plan.provider_account_id = account.id
        await session.commit()
        print("Demo seed complete (additive; existing records preserved):")
        print(f"- platform admin phone: {DEMO_ADMIN_PHONE}")
        print(f"- owner portal phone: {DEMO_OWNER_PHONE}")
        print(f"- OSM claim fixture: {osm_fixture.id}")
        for item in created:
            print(f"- {item}")


if __name__ == "__main__":
    asyncio.run(main())
