import asyncio

from sqlalchemy import select

from app.core.database import SessionFactory
from app.modules.car_washes.models import CarWash, WashStation


async def main() -> None:
    async with SessionFactory() as session:
        existing = await session.scalar(select(CarWash).where(CarWash.name == "AllWashing Demo Minsk"))
        if existing is not None:
            print("Demo data already exists")
            return
        wash = CarWash(
            name="AllWashing Demo Minsk",
            city="Минск",
            address="Минск, проспект Независимости, 1",
            latitude=53.9006,
            longitude=27.5590,
            is_open_24_7=True,
            minimum_price_minor=500,
        )
        wash.stations = [WashStation(number=index) for index in range(1, 5)]
        session.add(wash)
        await session.commit()
        print(f"Created demo car wash: {wash.id}")


if __name__ == "__main__":
    asyncio.run(main())
