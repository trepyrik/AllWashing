import asyncio
from datetime import UTC, datetime

from sqlalchemy import select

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


async def main() -> None:
    async with SessionFactory() as session:
        existing = await session.scalar(
            select(CarWash).where(CarWash.name == "AllWashing Demo Minsk")
        )
        if existing is not None:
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
        for program in programs:
            program.car_wash_id = wash.id
            session.add(program)
        await session.flush()
        prices = {"WATER": 180, "FOAM": 240, "WAX": 210, "OSMOSIS": 190}
        version.rates = [
            TariffRate(program_id=program.id, price_minor_per_minute=prices[program.code])
            for program in programs
        ]
        await session.flush()
        for station in stations:
            station.active_tariff_version_id = version.id
            station.qr_codes = [StationQrCode()]
        await session.commit()
        print(f"Created demo car wash: {wash.id}")
        for station in stations:
            print(f"Station {station.number} QR: {station.qr_codes[0].public_token}")


if __name__ == "__main__":
    asyncio.run(main())
