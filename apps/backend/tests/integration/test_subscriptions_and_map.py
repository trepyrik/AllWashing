from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import SessionFactory
from app.core.dependencies import get_current_user
from app.core.errors import ForbiddenError
from app.integrations.payment_provider.fake import FakePaymentProvider
from app.main import app
from app.modules.car_washes.models import (
    CarWash,
    Company,
    CompanyStatus,
    StationQrCode,
    TariffPlan,
    TariffVersion,
    TariffVersionStatus,
    WashStation,
)
from app.modules.equipment.models import EquipmentCommand
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payments.models import PaymentPurpose, PaymentStatus, PaymentTransaction
from app.modules.payments.state_machine import PaymentStateMachine
from app.modules.reservations.models import StationReservation
from app.modules.reservations.service import create_reservation
from app.modules.subscriptions.models import (
    SubscriptionOrder,
    SubscriptionOrderStatus,
    SubscriptionPlan,
    SubscriptionPlanCarWash,
    SubscriptionPlanCode,
    UserSubscription,
    UserSubscriptionStatus,
)
from app.modules.subscriptions.service import (
    access_for_wash,
    authorize_purchase_and_enqueue_capture,
    catalog,
    create_purchase,
    get_effective_subscription,
    get_plan_by_code,
    synchronize_subscription_with_payment,
)
from app.modules.users.models import User, UserRole

pytestmark = pytest.mark.integration


async def unique_test_phone(db: AsyncSession) -> str:
    for _ in range(20):
        subscriber = 2_000_000 + uuid4().int % 8_000_000
        phone = f"+37529{subscriber:07d}"
        if await db.scalar(select(User.id).where(User.phone == phone)) is None:
            return phone
    raise AssertionError("Could not allocate a unique test phone")


async def make_user(*, role: UserRole = UserRole.CLIENT) -> User:
    async with SessionFactory() as db:
        user = User(phone=await unique_test_phone(db), role=role)
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user


async def authenticate(client: AsyncClient, user: User) -> dict[str, str]:
    code = get_settings().auth_dev_code
    assert code is not None
    requested = await client.post("/api/v1/auth/request-code", json={"phone": user.phone})
    assert requested.status_code == 202
    verified = await client.post(
        "/api/v1/auth/verify-code", json={"phone": user.phone, "code": code}
    )
    assert verified.status_code == 200
    return {"Authorization": f"Bearer {verified.json()['access_token']}"}


async def make_wash(
    *, latitude: float = 0.0, longitude: float = 0.0
) -> tuple[CarWash, WashStation, StationQrCode]:
    async with SessionFactory() as db:
        company = Company(name=f"Subscription Company {uuid4()}", status=CompanyStatus.ACTIVE)
        wash = CarWash(
            company=company,
            name=f"Subscription Wash {uuid4()}",
            city="Demo",
            address="Demo address",
            latitude=latitude,
            longitude=longitude,
            is_active=True,
            minimum_price_minor=500,
        )
        plan = TariffPlan(name="Main")
        wash.tariff_plans = [plan]
        tariff = TariffVersion(
            version=1,
            status=TariffVersionStatus.PUBLISHED,
            effective_from=datetime.now(UTC),
        )
        plan.versions = [tariff]
        station = WashStation(number=1, name="Station")
        wash.stations = [station]
        db.add(wash)
        await db.flush()
        station.active_tariff_version_id = tariff.id
        qr = StationQrCode(station_id=station.id)
        db.add(qr)
        await db.commit()
        for item in (wash, station, qr):
            await db.refresh(item)
        return wash, station, qr


async def assign(wash: CarWash, code: SubscriptionPlanCode) -> SubscriptionPlan:
    async with SessionFactory() as db:
        plan = await db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.code == code))
        assert plan is not None
        db.add(SubscriptionPlanCarWash(plan_id=plan.id, car_wash_id=wash.id))
        await db.commit()
        await db.refresh(plan)
        return plan


async def activate(user: User, code: SubscriptionPlanCode, *, expired: bool = False) -> None:
    async with SessionFactory() as db:
        plan = await db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.code == code))
        assert plan is not None
        now = datetime.now(UTC)
        db.add(
            UserSubscription(
                user_id=user.id,
                plan_id=plan.id,
                status=UserSubscriptionStatus.ACTIVE,
                starts_at=now - timedelta(days=31 if expired else 1),
                expires_at=now - timedelta(seconds=1) if expired else now + timedelta(days=29),
            )
        )
        await db.commit()


@pytest.mark.asyncio
async def test_new_user_has_effective_free_plan_and_catalog() -> None:
    user = await make_user()
    async with SessionFactory() as db:
        effective = await get_effective_subscription(db, user.id)
        plans = await catalog(db, user.id)
    assert effective.plan.code == SubscriptionPlanCode.FREE
    assert effective.subscription is None
    assert [item.code for item in plans] == ["FREE", "PLUS", "MAX"]
    assert next(item for item in plans if item.code == "FREE").is_current


@pytest.mark.asyncio
async def test_plus_inherits_free_and_plus_but_not_max_only() -> None:
    user = await make_user()
    free_wash, _, _ = await make_wash()
    plus_wash, _, _ = await make_wash(latitude=0.1)
    max_wash, _, _ = await make_wash(latitude=0.2)
    await assign(free_wash, SubscriptionPlanCode.FREE)
    await assign(plus_wash, SubscriptionPlanCode.PLUS)
    await activate(user, SubscriptionPlanCode.PLUS)
    async with SessionFactory() as db:
        free_access = await access_for_wash(db, user_id=user.id, car_wash_id=free_wash.id)
        plus_access = await access_for_wash(db, user_id=user.id, car_wash_id=plus_wash.id)
        max_access = await access_for_wash(db, user_id=user.id, car_wash_id=max_wash.id)
    assert free_access[0] is True
    assert plus_access[0] is True
    assert max_access[0] is False
    assert max_access[2] == SubscriptionPlanCode.MAX


@pytest.mark.asyncio
async def test_max_includes_all_active_washes() -> None:
    user = await make_user()
    wash, _, _ = await make_wash()
    await activate(user, SubscriptionPlanCode.MAX)
    async with SessionFactory() as db:
        allowed, current, required = await access_for_wash(db, user_id=user.id, car_wash_id=wash.id)
    assert allowed is True
    assert current == SubscriptionPlanCode.MAX
    assert required == SubscriptionPlanCode.MAX


@pytest.mark.asyncio
async def test_expired_paid_subscription_falls_back_to_free() -> None:
    user = await make_user()
    await activate(user, SubscriptionPlanCode.PLUS, expired=True)
    async with SessionFactory() as db:
        effective = await get_effective_subscription(db, user.id)
    assert effective.plan.code == SubscriptionPlanCode.FREE
    assert effective.subscription is None


@pytest.mark.asyncio
async def test_reservation_and_qr_cannot_bypass_plan_access() -> None:
    user = await make_user()
    wash, station, qr = await make_wash(latitude=1.0, longitude=1.0)
    async with SessionFactory() as db:
        with pytest.raises(ForbiddenError) as denied:
            await create_reservation(db, station_id=station.id, user_id=user.id)
    assert denied.value.code == "subscription_upgrade_required"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(f"/api/v1/qr/{qr.public_token}")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "subscription_upgrade_required"
    assert wash.id is not None


@pytest.mark.asyncio
async def test_authenticated_reads_then_reservation_post_uses_clean_service_transaction() -> None:
    user = await make_user()
    wash, station, _ = await make_wash(latitude=2.0, longitude=2.0)
    await assign(wash, SubscriptionPlanCode.FREE)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers = await authenticate(client, user)
        entitlement = await client.get("/api/v1/subscriptions/me", headers=headers)
        detail = await client.get(f"/api/v1/car-washes/{wash.id}", headers=headers)
        reservation = await client.post(
            f"/api/v1/stations/{station.id}/reservations", headers=headers
        )

    assert entitlement.status_code == 200
    assert entitlement.json()["code"] == "FREE"
    assert detail.status_code == 200
    assert reservation.status_code == 201
    payload = reservation.json()
    assert payload["station_id"] == str(station.id)
    assert payload["tariff_version_id"] == str(station.active_tariff_version_id)
    assert payload["status"] == "ACTIVE"
    assert payload["allowed_payment_amounts_minor"] == [500, 1000, 1500, 2000]

    async with SessionFactory() as db:
        stored = list(
            (
                await db.scalars(
                    select(StationReservation).where(
                        StationReservation.user_id == user.id,
                        StationReservation.station_id == station.id,
                    )
                )
            ).all()
        )
    assert len(stored) == 1


async def configured_paid_plan(user: User) -> tuple[SubscriptionPlan, PaymentProviderAccount]:
    async with SessionFactory() as db:
        company = Company(name=f"Subscription Merchant {uuid4()}", status=CompanyStatus.ACTIVE)
        db.add(company)
        await db.flush()
        account = PaymentProviderAccount(
            company_id=company.id,
            provider="fake",
            provider_mode=PaymentProviderAccountMode.SANDBOX,
            external_merchant_id=f"subscription-{uuid4()}",
            credential_reference="fake/test",
            status=PaymentProviderAccountStatus.ACTIVE,
            is_default=True,
            activated_at=datetime.now(UTC),
        )
        db.add(account)
        await db.flush()
        plan = await db.scalar(
            select(SubscriptionPlan)
            .where(SubscriptionPlan.code == SubscriptionPlanCode.PLUS)
            .with_for_update()
        )
        assert plan is not None
        plan.price_minor = 2990
        plan.currency = "BYN"
        plan.duration_days = 30
        plan.provider_account_id = account.id
        plan.is_active = True
        await db.commit()
        await db.refresh(plan)
        await db.refresh(account)
        return plan, account


@pytest.mark.asyncio
async def test_subscription_purchase_is_server_priced_and_idempotent() -> None:
    user = await make_user()
    plan, _ = await configured_paid_plan(user)
    async with SessionFactory() as db:
        first = await create_purchase(
            db,
            user=user,
            plan_id=plan.id,
            idempotency_key="subscription-idempotent",
            provider=FakePaymentProvider(),
        )
    async with SessionFactory() as db:
        replay = await create_purchase(
            db,
            user=user,
            plan_id=plan.id,
            idempotency_key="subscription-idempotent",
            provider=FakePaymentProvider(),
        )
    assert first.order_id == replay.order_id
    assert first.payment_id == replay.payment_id
    assert first.amount_minor == 2990
    assert first.currency == "BYN"


@pytest.mark.asyncio
async def test_authenticated_catalog_then_purchase_is_atomic_and_idempotent(monkeypatch) -> None:
    user = await make_user()
    plan, _ = await configured_paid_plan(user)
    provider = FakePaymentProvider()
    create_authorization = AsyncMock(wraps=provider.create_authorization)
    monkeypatch.setattr(provider, "create_authorization", create_authorization)

    async def resolve_provider(*_args, **_kwargs):
        return provider

    monkeypatch.setattr(
        "app.modules.subscriptions.service.get_payment_provider_for_account", resolve_provider
    )
    async with SessionFactory() as db:
        equipment_before = int(
            await db.scalar(select(func.count()).select_from(EquipmentCommand)) or 0
        )

    key = f"subscription-api-{uuid4()}"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers = await authenticate(client, user)
        current = await client.get("/api/v1/subscriptions/me", headers=headers)
        catalog_response = await client.get("/api/v1/subscriptions/plans", headers=headers)
        purchase_headers = {**headers, "Idempotency-Key": key}
        first = await client.post(
            "/api/v1/subscriptions/purchases",
            headers=purchase_headers,
            json={"plan_id": str(plan.id)},
        )
        replay = await client.post(
            "/api/v1/subscriptions/purchases",
            headers=purchase_headers,
            json={"plan_id": str(plan.id)},
        )

    assert current.status_code == 200
    assert current.json()["code"] == "FREE"
    assert catalog_response.status_code == 200
    assert first.status_code == 201
    assert replay.status_code == 201
    assert replay.json() == first.json()
    assert first.json()["amount_minor"] == plan.price_minor
    assert first.json()["currency"] == plan.currency
    assert create_authorization.await_count == 1

    async with SessionFactory() as db:
        orders = list(
            (
                await db.scalars(
                    select(SubscriptionOrder).where(
                        SubscriptionOrder.user_id == user.id,
                        SubscriptionOrder.idempotency_key == key,
                    )
                )
            ).all()
        )
        assert len(orders) == 1
        payments = list(
            (
                await db.scalars(
                    select(PaymentTransaction).where(
                        PaymentTransaction.subscription_order_id == orders[0].id
                    )
                )
            ).all()
        )
        equipment_after = int(
            await db.scalar(select(func.count()).select_from(EquipmentCommand)) or 0
        )
    assert len(payments) == 1
    assert payments[0].purpose == PaymentPurpose.SUBSCRIPTION_PURCHASE
    assert equipment_after == equipment_before


@pytest.mark.asyncio
async def test_paid_capture_activates_subscription_without_equipment() -> None:
    user = await make_user()
    plan, _ = await configured_paid_plan(user)
    async with SessionFactory() as db:
        purchase = await create_purchase(
            db,
            user=user,
            plan_id=plan.id,
            idempotency_key=f"subscription-{uuid4()}",
            provider=FakePaymentProvider(),
        )
    async with SessionFactory() as db, db.begin():
        payment = await db.get(PaymentTransaction, purchase.payment_id, with_for_update=True)
        assert payment is not None
        payment.provider_transaction_id = f"subscription-auth-{uuid4()}"
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus(purchase.payment_status),
            new_status=PaymentStatus.AUTHORIZED,
            db=db,
        )
        await authorize_purchase_and_enqueue_capture(db, payment)
        assert payment.status == PaymentStatus.CAPTURE_PENDING
        assert (
            await db.scalar(
                select(UserSubscription).where(UserSubscription.payment_id == payment.id)
            )
        ) is None
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.CAPTURE_PENDING,
            new_status=PaymentStatus.PAID,
            db=db,
        )
        await synchronize_subscription_with_payment(db, payment)
    async with SessionFactory() as db:
        subscription = await db.scalar(
            select(UserSubscription).where(UserSubscription.payment_id == purchase.payment_id)
        )
        order = await db.get(SubscriptionOrder, purchase.order_id)
    assert subscription is not None
    assert subscription.status == UserSubscriptionStatus.ACTIVE
    assert order is not None and order.status == SubscriptionOrderStatus.ACTIVE


@pytest.mark.asyncio
async def test_failed_subscription_payment_never_activates() -> None:
    user = await make_user()
    plan, _ = await configured_paid_plan(user)
    async with SessionFactory() as db:
        purchase = await create_purchase(
            db,
            user=user,
            plan_id=plan.id,
            idempotency_key=f"subscription-{uuid4()}",
            provider=FakePaymentProvider(),
        )
    async with SessionFactory() as db, db.begin():
        payment = await db.get(PaymentTransaction, purchase.payment_id, with_for_update=True)
        assert payment is not None
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus(purchase.payment_status),
            new_status=PaymentStatus.FAILED,
            db=db,
        )
        await synchronize_subscription_with_payment(db, payment)
    async with SessionFactory() as db:
        subscription = await db.scalar(
            select(UserSubscription).where(UserSubscription.payment_id == purchase.payment_id)
        )
        order = await db.get(SubscriptionOrder, purchase.order_id)
    assert subscription is None
    assert order is not None and order.status == SubscriptionOrderStatus.FAILED


@pytest.mark.asyncio
async def test_nearby_uses_distance_order_and_plan_filter() -> None:
    near, _, _ = await make_wash(latitude=-20.0, longitude=-20.0)
    far, _, _ = await make_wash(latitude=-20.05, longitude=-20.05)
    await assign(near, SubscriptionPlanCode.FREE)
    await assign(far, SubscriptionPlanCode.PLUS)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/v1/car-washes/nearby",
            params={"lat": -20.0, "lon": -20.0, "radius": 10_000, "sort": "nearest"},
        )
        plus_only = await client.get(
            "/api/v1/car-washes/nearby",
            params={
                "lat": -20.0,
                "lon": -20.0,
                "radius": 10_000,
                "plan": "PLUS",
            },
        )
    assert response.status_code == 200
    ids = [item["id"] for item in response.json()]
    assert ids[:2] == [str(near.id), str(far.id)]
    assert plus_only.status_code == 200
    assert [item["id"] for item in plus_only.json()] == [str(far.id)]


@pytest.mark.asyncio
async def test_catalog_only_wash_is_public_and_has_no_entitlement_or_price() -> None:
    async with SessionFactory() as db:
        wash = CarWash(
            name="OSM Catalog Wash",
            city="Минск",
            address="Адрес не указан",
            latitude=53.91,
            longitude=27.57,
            is_integrated=False,
            minimum_price_minor=None,
            external_source="openstreetmap",
            external_type="way",
            external_id="12345",
            source_name=None,
            opening_hours="Mo-Su 08:00-22:00",
        )
        db.add(wash)
        await db.flush()
        wash.minimum_price_minor = None
        await db.commit()
        await db.refresh(wash)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        nearby = await client.get(
            "/api/v1/car-washes/nearby",
            params={"lat": 53.91, "lon": 27.57, "radius": 1000, "source": "catalog"},
        )
        detail = await client.get(f"/api/v1/car-washes/{wash.id}")

    assert nearby.status_code == 200
    item = next(item for item in nearby.json() if item["id"] == str(wash.id))
    assert item["source"] == "openstreetmap"
    assert item["is_integrated"] is False
    assert item["required_plan"] is None
    assert item["is_accessible"] is False
    assert item["minimum_price_minor"] is None
    assert detail.status_code == 200
    assert detail.json()["stations"] == []
    assert detail.json()["programs"] == []


@pytest.mark.asyncio
async def test_map_viewport_returns_minsk_catalog_and_integrated_rows() -> None:
    async with SessionFactory() as db:
        integrated = CarWash(
            name=f"Viewport Integrated {uuid4()}",
            city="Минск",
            address="Viewport integrated",
            latitude=53.95,
            longitude=27.60,
            is_integrated=True,
            minimum_price_minor=700,
        )
        catalog_wash = CarWash(
            name=f"Viewport Catalog {uuid4()}",
            city="Мінск",
            address="Viewport catalog",
            latitude=53.951,
            longitude=27.601,
            is_integrated=False,
            minimum_price_minor=None,
            external_source="openstreetmap",
            external_type="node",
            external_id=str(uuid4()),
        )
        inactive = CarWash(
            name=f"Viewport Inactive {uuid4()}",
            city="Минск",
            address="Viewport inactive",
            latitude=53.952,
            longitude=27.602,
            is_integrated=True,
            is_active=False,
        )
        db.add_all([integrated, catalog_wash, inactive])
        await db.flush()
        free = await db.scalar(
            select(SubscriptionPlan).where(SubscriptionPlan.code == SubscriptionPlanCode.FREE)
        )
        assert free is not None
        db.add(SubscriptionPlanCarWash(plan_id=free.id, car_wash_id=integrated.id))
        await db.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/v1/car-washes/map",
            params={
                "south": 53.94,
                "west": 27.59,
                "north": 53.96,
                "east": 27.62,
                "source": "all",
            },
        )
        catalog_response = await client.get(
            "/api/v1/car-washes/map",
            params={
                "south": 53.94,
                "west": 27.59,
                "north": 53.96,
                "east": 27.62,
                "source": "catalog",
            },
        )
        free_response = await client.get(
            "/api/v1/car-washes/map",
            params={
                "south": 53.94,
                "west": 27.59,
                "north": 53.96,
                "east": 27.62,
                "source": "integrated",
                "plan": "FREE",
            },
        )
        empty_response = await client.get(
            "/api/v1/car-washes/map",
            params={"south": 1, "west": 1, "north": 2, "east": 2},
        )
        invalid_response = await client.get(
            "/api/v1/car-washes/map",
            params={"south": 54, "west": 27, "north": 53, "east": 28},
        )

    assert response.status_code == 200
    payload = response.json()
    returned_ids = {item["id"] for item in payload["items"]}
    assert {str(integrated.id), str(catalog_wash.id)} <= returned_ids
    assert str(inactive.id) not in returned_ids
    assert payload["truncated"] is False
    assert payload["count"] == len(payload["items"])
    assert catalog_response.status_code == 200
    assert [item["id"] for item in catalog_response.json()["items"]] == [str(catalog_wash.id)]
    assert free_response.status_code == 200
    assert [item["id"] for item in free_response.json()["items"]] == [str(integrated.id)]
    assert empty_response.status_code == 200
    assert empty_response.json()["items"] == []
    assert empty_response.json()["truncated"] is False
    assert invalid_response.status_code == 422


@pytest.mark.asyncio
async def test_recommended_ranking_prioritizes_access_before_distance() -> None:
    near_locked, _, _ = await make_wash(latitude=-21.0, longitude=-21.0)
    farther_free, _, _ = await make_wash(latitude=-21.02, longitude=-21.02)
    await assign(near_locked, SubscriptionPlanCode.PLUS)
    await assign(farther_free, SubscriptionPlanCode.FREE)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/v1/car-washes/nearby",
            params={"lat": -21.0, "lon": -21.0, "radius": 10_000, "sort": "recommended"},
        )
    assert response.status_code == 200
    ids = [item["id"] for item in response.json()]
    assert ids.index(str(farther_free.id)) < ids.index(str(near_locked.id))


@pytest.mark.asyncio
async def test_client_role_cannot_administer_subscription_plans() -> None:
    user = await make_user()
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/v1/admin/subscriptions/plans")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_platform_admin_can_update_plan_and_wash_assignments() -> None:
    admin = await make_user(role=UserRole.PLATFORM_ADMIN)
    wash, _, _ = await make_wash(latitude=-22.0, longitude=-22.0)
    async with SessionFactory() as db:
        plus = await get_plan_by_code(db, SubscriptionPlanCode.PLUS)
        plus_id = plus.id
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            patched = await client.patch(
                f"/api/v1/admin/subscriptions/plans/{plus_id}",
                json={"price_minor": 3190, "duration_days": 31},
            )
            assigned = await client.put(
                f"/api/v1/admin/subscriptions/plans/{plus_id}/car-washes",
                json={"car_wash_ids": [str(wash.id)]},
            )
            listed = await client.get(f"/api/v1/admin/subscriptions/plans/{plus_id}/car-washes")
    finally:
        app.dependency_overrides.clear()
    assert patched.status_code == 200
    assert patched.json()["price_minor"] == 3190
    assert patched.json()["duration_days"] == 31
    assert assigned.status_code == 204
    assert listed.status_code == 200
    assert listed.json() == [str(wash.id)]


@pytest.mark.asyncio
async def test_otp_refresh_rotation_and_logout_revoke_tokens() -> None:
    async with SessionFactory() as db:
        phone = await unique_test_phone(db)
        db.add(User(phone=phone))
        await db.commit()
    code = get_settings().auth_dev_code
    assert code is not None
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (
            await client.post("/api/v1/auth/request-code", json={"phone": phone})
        ).status_code == 202
        verified = await client.post(
            "/api/v1/auth/verify-code", json={"phone": phone, "code": code}
        )
        assert verified.status_code == 200
        tokens = verified.json()
        rotated = await client.post(
            "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        )
        assert rotated.status_code == 200
        assert (
            await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
            )
        ).status_code == 401
        new_tokens = rotated.json()
        logout = await client.post(
            "/api/v1/auth/logout",
            json={"refresh_token": new_tokens["refresh_token"]},
            headers={"Authorization": f"Bearer {new_tokens['access_token']}"},
        )
        assert logout.status_code == 204
        assert (
            await client.get(
                "/api/v1/users/me",
                headers={"Authorization": f"Bearer {new_tokens['access_token']}"},
            )
        ).status_code == 401
