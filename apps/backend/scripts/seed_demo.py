import asyncio
from datetime import UTC, datetime

from sqlalchemy import select

from app.core.config import AppEnvironment, get_settings
from app.core.database import SessionFactory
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
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)


async def main() -> None:
    if get_settings().env not in {AppEnvironment.DEVELOPMENT, AppEnvironment.TEST}:
        raise RuntimeError("Demo payment-account seed is allowed only in development/test")
    async with SessionFactory() as session:
        existing = await session.scalar(
            select(CarWash).where(CarWash.name == "AllWashing Demo Minsk")
        )
        if existing is not None:
            account = await session.scalar(
                select(PaymentProviderAccount).where(
                    PaymentProviderAccount.company_id == existing.company_id,
                    PaymentProviderAccount.provider == "fake",
                    PaymentProviderAccount.provider_mode == PaymentProviderAccountMode.SANDBOX,
                    PaymentProviderAccount.is_default.is_(True),
                )
            )
            if account is None and existing.company_id is not None:
                session.add(
                    PaymentProviderAccount(
                        company_id=existing.company_id,
                        provider="fake",
                        provider_mode=PaymentProviderAccountMode.SANDBOX,
                        external_merchant_id="demo_merchant",
                        credential_reference="fake/demo",
                        status=PaymentProviderAccountStatus.ACTIVE,
                        is_default=True,
                        activated_at=datetime.now(UTC),
                    )
                )
                await session.commit()
            print("Demo data already exists")
            return

        company = Company(name="AllWashing Demo Partner", status=CompanyStatus.ACTIVE)
        wash = CarWash(
            company=company,
            name="AllWashing Demo Minsk",
            city="Минск",
            address="Минск, проспект Независимости, 1",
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
        session.add(
            PaymentProviderAccount(
                company_id=company.id,
                provider="fake",
                provider_mode=PaymentProviderAccountMode.SANDBOX,
                external_merchant_id="demo_merchant",
                credential_reference="fake/demo",
                status=PaymentProviderAccountStatus.ACTIVE,
                is_default=True,
                activated_at=datetime.now(UTC),
            )
        )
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
        for station in stations:
            station.active_tariff_version_id = version.id
            session.add(StationQrCode(station_id=station.id))
        await session.commit()
        print(f"Created demo car wash: {wash.id}")
        for station in stations:
            qr = await session.scalar(
                select(StationQrCode).where(StationQrCode.station_id == station.id)
            )
            print(f"Station {station.number} QR: {qr.public_token if qr else 'not issued'}")


if __name__ == "__main__":
    asyncio.run(main())
