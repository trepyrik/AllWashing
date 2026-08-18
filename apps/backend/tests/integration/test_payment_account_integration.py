import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.database import SessionFactory
from app.core.dependencies import get_current_user
from app.core.errors import ForbiddenError
from app.main import app
from app.modules.audit.models import AuditLog
from app.modules.car_washes.models import CarWash, Company, CompanyStatus, CompanyUser
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payment_accounts.schemas import (
    PaymentProviderAccountCreate,
    PaymentProviderAccountPatch,
)
from app.modules.payment_accounts.service import (
    activate_account,
    create_account,
    disable_account,
    make_default_account,
    suspend_account,
    update_account,
)
from app.modules.users.models import User, UserRole

pytestmark = pytest.mark.integration


@dataclass
class Tenant:
    company: Company
    wash: CarWash
    admin: User
    owner: User
    customer: User


async def make_tenant() -> Tenant:
    async with SessionFactory() as db:
        company = Company(name=f"Merchant Company {uuid4()}", status=CompanyStatus.ACTIVE)
        wash = CarWash(
            company=company,
            name=f"Merchant Wash {uuid4()}",
            city="Minsk",
            address="Merchant test address",
            latitude=53.9,
            longitude=27.56,
        )
        admin = User(phone=f"+37544{uuid4().int % 10_000_000:07d}", role=UserRole.PLATFORM_ADMIN)
        owner = User(phone=f"+37533{uuid4().int % 10_000_000:07d}", role=UserRole.OWNER)
        customer = User(phone=f"+37529{uuid4().int % 10_000_000:07d}")
        db.add_all([wash, admin, owner, customer])
        await db.flush()
        db.add(CompanyUser(company_id=company.id, user_id=owner.id, role="OWNER"))
        await db.commit()
        for item in (company, wash, admin, owner, customer):
            await db.refresh(item)
        return Tenant(company=company, wash=wash, admin=admin, owner=owner, customer=customer)


def account_for(
    tenant: Tenant,
    *,
    is_default: bool = False,
    car_wash_id: UUID | None = None,
) -> PaymentProviderAccount:
    return PaymentProviderAccount(
        company_id=tenant.company.id,
        car_wash_id=car_wash_id,
        provider="fake",
        provider_mode=PaymentProviderAccountMode.SANDBOX,
        external_merchant_id=f"integration_merchant_{uuid4()}",
        credential_reference="fake/test",
        status=PaymentProviderAccountStatus.ACTIVE,
        is_default=is_default,
        activated_at=datetime.now(UTC),
    )


@pytest.mark.asyncio
async def test_cross_company_car_wash_assignment_is_rejected() -> None:
    first = await make_tenant()
    second = await make_tenant()
    async with SessionFactory() as db:
        with pytest.raises(ForbiddenError, match="unavailable for this company"):
            await create_account(
                db,
                payload=PaymentProviderAccountCreate(
                    company_id=first.company.id,
                    car_wash_id=second.wash.id,
                    provider="fake",
                    provider_mode=PaymentProviderAccountMode.SANDBOX,
                    external_merchant_id=f"attack_{uuid4()}",
                    credential_reference="fake/test",
                ),
                actor_user_id=first.admin.id,
            )


@pytest.mark.asyncio
async def test_admin_owner_and_customer_account_rbac_and_sanitization() -> None:
    tenant = await make_tenant()
    async with SessionFactory() as db:
        configured = account_for(tenant, is_default=True)
        db.add(configured)
        await db.commit()

    async def admin_override() -> User:
        return tenant.admin

    async def owner_override() -> User:
        return tenant.owner

    async def customer_override() -> User:
        return tenant.customer

    app.dependency_overrides[get_current_user] = admin_override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                "/api/v1/admin/payment-provider-accounts",
                json={
                    "company_id": str(tenant.company.id),
                    "provider": "fake",
                    "provider_mode": "SANDBOX",
                    "external_merchant_id": f"admin_created_{uuid4()}",
                    "credential_reference": "fake/test",
                },
            )
            assert created.status_code == 201
            assert created.json()["status"] == "PENDING"

        app.dependency_overrides[get_current_user] = owner_override
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            mutation = await client.post(
                f"/api/v1/admin/payment-provider-accounts/{configured.id}/disable"
            )
            admin_read = await client.get(
                f"/api/v1/admin/payment-provider-accounts/{configured.id}"
            )
            safe_read = await client.get(
                f"/api/v1/owner/car-washes/{tenant.wash.id}/payment-provider-account"
            )
            assert mutation.status_code == 403
            assert admin_read.status_code == 403
            assert safe_read.status_code == 200
            assert safe_read.json() == {
                "configured": True,
                "provider": "fake",
                "mode": "SANDBOX",
                "status": "ACTIVE",
                "car_wash_specific": False,
            }
            serialized = safe_read.text
            assert "credential_reference" not in serialized
            assert "external_merchant_id" not in serialized
            assert "fake/test" not in serialized

        app.dependency_overrides[get_current_user] = customer_override
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (
                await client.get(f"/api/v1/admin/payment-provider-accounts/{configured.id}")
            ).status_code == 403
            assert (
                await client.get(
                    f"/api/v1/owner/car-washes/{tenant.wash.id}/payment-provider-account"
                )
            ).status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_lifecycle_changes_emit_secret_safe_audit_events() -> None:
    tenant = await make_tenant()
    async with SessionFactory() as db:
        created = await create_account(
            db,
            payload=PaymentProviderAccountCreate(
                company_id=tenant.company.id,
                provider="fake",
                provider_mode=PaymentProviderAccountMode.SANDBOX,
                external_merchant_id=f"lifecycle_{uuid4()}",
                credential_reference="fake/test",
            ),
            actor_user_id=tenant.admin.id,
        )
        await update_account(
            db,
            account_id=created.id,
            payload=PaymentProviderAccountPatch(credential_reference="fake/demo"),
            actor_user_id=tenant.admin.id,
        )
        await activate_account(db, account_id=created.id, actor_user_id=tenant.admin.id)
        await make_default_account(db, account_id=created.id, actor_user_id=tenant.admin.id)
        await suspend_account(db, account_id=created.id, actor_user_id=tenant.admin.id)
        await activate_account(db, account_id=created.id, actor_user_id=tenant.admin.id)
        await disable_account(db, account_id=created.id, actor_user_id=tenant.admin.id)
        await db.commit()

        audit_rows = list(
            (
                await db.scalars(
                    select(AuditLog).where(
                        AuditLog.entity_type == "payment_provider_account",
                        AuditLog.entity_id == created.id,
                    )
                )
            ).all()
        )
        event_types = {row.event_type for row in audit_rows}
        assert {
            "PAYMENT_ACCOUNT_CREATED",
            "PAYMENT_ACCOUNT_UPDATED",
            "PAYMENT_ACCOUNT_ACTIVATED",
            "PAYMENT_ACCOUNT_DEFAULT_CHANGED",
            "PAYMENT_ACCOUNT_SUSPENDED",
            "PAYMENT_ACCOUNT_DISABLED",
        } <= event_types
        audit_output = repr([row.data for row in audit_rows])
        assert "fake/test" not in audit_output
        assert "fake/demo" not in audit_output
        assert "credential_reference" not in audit_output


@pytest.mark.asyncio
async def test_concurrent_default_changes_leave_exactly_one_default() -> None:
    tenant = await make_tenant()
    async with SessionFactory() as db:
        first = account_for(tenant)
        second = account_for(tenant)
        db.add_all([first, second])
        await db.commit()
        first_id = first.id
        second_id = second.id

    async def make_default(account_id: UUID) -> None:
        async with SessionFactory() as db:
            await make_default_account(db, account_id=account_id, actor_user_id=tenant.admin.id)
            await db.commit()

    await asyncio.gather(make_default(first_id), make_default(second_id))

    async with SessionFactory() as db:
        default_count = await db.scalar(
            select(func.count(PaymentProviderAccount.id)).where(
                PaymentProviderAccount.company_id == tenant.company.id,
                PaymentProviderAccount.provider == "fake",
                PaymentProviderAccount.provider_mode == PaymentProviderAccountMode.SANDBOX,
                PaymentProviderAccount.status == PaymentProviderAccountStatus.ACTIVE,
                PaymentProviderAccount.is_default.is_(True),
            )
        )
        assert default_count == 1
