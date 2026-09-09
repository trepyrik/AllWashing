from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.database import SessionFactory
from app.modules.car_washes.models import CarWash, Company, CompanyStatus
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from scripts.archive_generated_washes import archive_generated_washes

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_archive_preserves_history_and_catalog_rows() -> None:
    suffix = uuid4()
    async with SessionFactory() as db:
        company = Company(name=f"Archive Company {suffix}", status=CompanyStatus.ACTIVE)
        db.add(company)
        await db.flush()
        safe = CarWash(
            company_id=company.id,
            name=f"Test Wash {suffix}",
            city="Minsk",
            address="Generated",
            latitude=53.9,
            longitude=27.56,
            is_integrated=True,
            is_active=True,
        )
        referenced = CarWash(
            company_id=company.id,
            name=f"Merchant Wash {uuid4()}",
            city="Minsk",
            address="Referenced generated",
            latitude=53.9,
            longitude=27.56,
            is_integrated=True,
            is_active=True,
        )
        real = CarWash(
            company_id=company.id,
            name=f"Physical Minsk Wash {suffix}",
            city="Minsk",
            address="Real integrated",
            latitude=53.9,
            longitude=27.56,
            is_integrated=True,
            is_active=True,
        )
        catalog = CarWash(
            name=f"Test Wash {uuid4()}",
            city="Minsk",
            address="Catalog row",
            latitude=53.9,
            longitude=27.56,
            is_integrated=False,
            is_active=True,
            minimum_price_minor=None,
            external_source="openstreetmap",
            external_type="node",
            external_id=str(uuid4()),
        )
        db.add_all([safe, referenced, real, catalog])
        await db.flush()
        db.add(
            PaymentProviderAccount(
                company_id=company.id,
                car_wash_id=referenced.id,
                provider="fake",
                provider_mode=PaymentProviderAccountMode.SANDBOX,
                external_merchant_id=f"archive-{suffix}",
                credential_reference="fake/test",
                status=PaymentProviderAccountStatus.DISABLED,
                is_default=False,
            )
        )
        await db.commit()

    dry_run = await archive_generated_washes(apply=False)
    assert dry_run.safe_to_deactivate >= 1
    assert dry_run.referenced >= 1

    applied = await archive_generated_washes(apply=True)
    assert applied.deactivated >= 1

    async with SessionFactory() as db:
        stored = {
            wash.name: wash
            for wash in (
                await db.scalars(
                    select(CarWash).where(
                        CarWash.id.in_([safe.id, referenced.id, real.id, catalog.id])
                    )
                )
            ).all()
        }
    assert stored[safe.name].is_active is False
    assert stored[referenced.name].is_active is True
    assert stored[real.name].is_active is True
    assert stored[catalog.name].is_active is True
