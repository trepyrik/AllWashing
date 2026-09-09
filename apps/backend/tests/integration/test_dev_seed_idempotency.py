import pytest
from sqlalchemy import func, select

from app.core.database import SessionFactory
from app.modules.car_washes.models import CarWash
from scripts.seed_demo import DEMO_EXTERNAL_SOURCE
from scripts.seed_demo import main as seed_demo

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_demo_seed_twice_keeps_the_same_stable_wash_count() -> None:
    await seed_demo()
    async with SessionFactory() as db:
        first_count = int(
            await db.scalar(
                select(func.count())
                .select_from(CarWash)
                .where(CarWash.external_source == DEMO_EXTERNAL_SOURCE)
            )
            or 0
        )

    await seed_demo()
    async with SessionFactory() as db:
        second_count = int(
            await db.scalar(
                select(func.count())
                .select_from(CarWash)
                .where(CarWash.external_source == DEMO_EXTERNAL_SOURCE)
            )
            or 0
        )

    assert first_count == 6
    assert second_count == first_count
