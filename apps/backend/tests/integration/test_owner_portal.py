from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import SessionFactory
from app.core.dependencies import get_current_user
from app.main import app
from app.modules.car_washes.models import (
    CarWash,
    Company,
    CompanyStatus,
    CompanyUser,
    ModerationRequestStatus,
    WashModerationRequest,
)
from app.modules.users.models import User, UserRole

pytestmark = pytest.mark.integration


async def make_user(role: UserRole) -> User:
    async with SessionFactory() as db:
        user = User(phone=f"+37529{2_000_000 + uuid4().int % 8_000_000:07d}", role=role)
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user


async def make_company(owner: User) -> Company:
    async with SessionFactory() as db:
        company = Company(name=f"Owner Portal {uuid4()}", status=CompanyStatus.ACTIVE)
        db.add(company)
        await db.flush()
        db.add(CompanyUser(company_id=company.id, user_id=owner.id, role="OWNER"))
        await db.commit()
        await db.refresh(company)
        return company


def as_user(user: User) -> None:
    app.dependency_overrides[get_current_user] = lambda: user


@pytest.mark.asyncio
async def test_owner_wash_is_invisible_until_admin_approval() -> None:
    owner = await make_user(UserRole.OWNER)
    admin = await make_user(UserRole.PLATFORM_ADMIN)
    company = await make_company(owner)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        try:
            as_user(owner)
            created = await client.post(
                "/api/v1/owner/car-washes",
                json={
                    "company_id": str(company.id),
                    "name": "Owner Draft",
                    "city": "Минск",
                    "address": "улица Тестовая, 1",
                    "latitude": 53.9,
                    "longitude": 27.56,
                    "is_open_24_7": True,
                },
            )
            assert created.status_code == 201
            wash = created.json()
            assert wash["lifecycle_status"] == "DRAFT"
            assert wash["is_active"] is False

            submitted = await client.post(
                f"/api/v1/owner/car-washes/{wash['id']}/submit",
                json={"note": "Ready for review"},
            )
            assert submitted.status_code == 201
            request_id = submitted.json()["id"]

            as_user(admin)
            queue = await client.get("/api/v1/admin/owner/moderation")
            assert queue.status_code == 200
            assert any(item["id"] == request_id for item in queue.json())
            approved = await client.post(
                f"/api/v1/admin/owner/moderation/{request_id}/approve", json={}
            )
            assert approved.status_code == 200

            as_user(owner)
            visible = await client.get("/api/v1/owner/car-washes")
            assert visible.status_code == 200
            assert visible.json()[0]["car_wash"]["lifecycle_status"] == "ACTIVE"
        finally:
            app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_osm_claim_is_scoped_idempotent_and_integrated_after_approval() -> None:
    owner = await make_user(UserRole.OWNER)
    admin = await make_user(UserRole.PLATFORM_ADMIN)
    company = await make_company(owner)
    async with SessionFactory() as db:
        catalog = CarWash(
            name="OSM Claim Candidate",
            city="Минск",
            address="улица OSM, 7",
            latitude=53.91,
            longitude=27.57,
            is_active=True,
            is_integrated=False,
            external_source="osm",
            external_type="node",
            external_id=f"node-{uuid4()}",
        )
        db.add(catalog)
        await db.commit()
        await db.refresh(catalog)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        try:
            as_user(owner)
            claimed = await client.post(
                f"/api/v1/owner/catalog/{catalog.id}/claim",
                json={"company_id": str(company.id), "note": "I operate this location"},
            )
            assert claimed.status_code == 201
            duplicate = await client.post(f"/api/v1/owner/catalog/{catalog.id}/claim", json={})
            assert duplicate.status_code == 409

            as_user(admin)
            approved = await client.post(
                f"/api/v1/admin/owner/claims/{claimed.json()['id']}/approve", json={}
            )
            assert approved.status_code == 200

            async with SessionFactory() as db:
                integrated = await db.get(CarWash, catalog.id)
                assert integrated is not None
                assert integrated.company_id == company.id
                assert integrated.is_integrated is True
                assert integrated.is_active is True
        finally:
            app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_osm_claim_approval_tolerates_previous_rejected_history() -> None:
    owner = await make_user(UserRole.OWNER)
    admin = await make_user(UserRole.PLATFORM_ADMIN)
    company = await make_company(owner)
    async with SessionFactory() as db:
        catalog = CarWash(
            name="OSM Claim With History",
            city="Минск",
            address="улица OSM History, 8",
            latitude=53.92,
            longitude=27.58,
            is_active=True,
            is_integrated=False,
            external_source="osm",
            external_type="node",
            external_id=f"node-{uuid4()}",
        )
        db.add(catalog)
        await db.flush()
        db.add(
            WashModerationRequest(
                car_wash_id=catalog.id,
                company_id=company.id,
                submitted_by_user_id=owner.id,
                request_type="OSM_CLAIM",
                status=ModerationRequestStatus.REJECTED,
            )
        )
        await db.commit()
        await db.refresh(catalog)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        try:
            as_user(owner)
            claimed = await client.post(
                f"/api/v1/owner/catalog/{catalog.id}/claim",
                json={"company_id": str(company.id)},
            )
            assert claimed.status_code == 201

            as_user(admin)
            approved = await client.post(
                f"/api/v1/admin/owner/moderation/{claimed.json()['id']}/approve",
                json={},
            )
            assert approved.status_code == 200

            async with SessionFactory() as db:
                integrated = await db.get(CarWash, catalog.id)
                assert integrated is not None
                assert integrated.is_integrated is True
                assert integrated.is_active is True
        finally:
            app.dependency_overrides.clear()
