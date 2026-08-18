import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.database import SessionFactory
from app.core.dependencies import get_current_user
from app.core.errors import ConflictError, DomainError, ForbiddenError
from app.integrations.equipment.fake import FakeEquipmentProvider
from app.integrations.payment_provider.base import AuthorizationResult
from app.integrations.payment_provider.bepaid import BePaidPaymentProvider
from app.integrations.payment_provider.errors import ProviderTimeoutError
from app.integrations.payment_provider.fake import FakePaymentProvider, sign_fake_webhook
from app.integrations.payment_provider.http import PaymentHttpClient
from app.main import app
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
from app.modules.equipment.models import EquipmentCommand, EquipmentCommandStatus
from app.modules.equipment.processor import process_available_commands
from app.modules.payment_accounts.credentials import (
    BePaidCredentials,
    InMemoryPaymentCredentialResolver,
)
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payment_accounts.resolver import PaymentAccountResolver
from app.modules.payment_accounts.service import make_default_account
from app.modules.payments.models import PaymentEvent, PaymentStatus, PaymentTransaction
from app.modules.payments.schemas import PaymentCreate
from app.modules.payments.service import create_payment, get_payment
from app.modules.payments.webhook_service import process_webhook
from app.modules.reservations.models import StationReservation
from app.modules.reservations.service import create_reservation
from app.modules.users.models import User, UserRole
from app.modules.wash_sessions.models import WashSession, WashSessionStatus

pytestmark = pytest.mark.integration


@dataclass
class Domain:
    company: Company
    wash: CarWash
    station: WashStation
    tariff: TariffVersion
    qr: StationQrCode
    account: PaymentProviderAccount
    users: list[User]


class TimeoutAuthorizationProvider(FakePaymentProvider):
    async def create_authorization(
        self,
        *,
        payment_id: str,
        amount_minor: int,
        currency: str,
        request_id: str,
        expires_at: datetime,
    ) -> AuthorizationResult:
        raise ProviderTimeoutError(provider_request_id="provider-request-timeout")


async def make_domain(
    *,
    user_count: int = 2,
    account_provider: str = "fake",
    external_merchant_id: str | None = None,
    credential_reference: str = "fake/test",
) -> Domain:
    async with SessionFactory() as db:
        company = Company(name=f"Test Company {uuid4()}", status=CompanyStatus.ACTIVE)
        wash = CarWash(
            company=company,
            name=f"Test Wash {uuid4()}",
            city="Minsk",
            address="Test address",
            latitude=53.9,
            longitude=27.56,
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
        station = WashStation(number=1, name="Station 1")
        wash.stations = [station]
        db.add(wash)
        await db.flush()
        account = PaymentProviderAccount(
            company_id=company.id,
            provider=account_provider,
            provider_mode=PaymentProviderAccountMode.SANDBOX,
            external_merchant_id=external_merchant_id or f"test_merchant_{uuid4()}",
            credential_reference=credential_reference,
            status=PaymentProviderAccountStatus.ACTIVE,
            is_default=True,
            activated_at=datetime.now(UTC),
        )
        db.add(account)
        program = WashProgram(car_wash_id=wash.id, code="WATER", name="Water")
        db.add(program)
        await db.flush()
        db.add(
            TariffRate(
                tariff_version_id=tariff.id,
                program_id=program.id,
                price_minor_per_minute=200,
            )
        )
        await db.flush()
        station.active_tariff_version_id = tariff.id
        qr = StationQrCode(station_id=station.id)
        users = [
            User(phone=f"+37529{uuid4().int % 10_000_000:07d}", role=UserRole.CLIENT)
            for _ in range(user_count)
        ]
        db.add_all([qr, *users])
        await db.commit()
        for item in [company, wash, station, tariff, qr, account, *users]:
            await db.refresh(item)
        return Domain(company, wash, station, tariff, qr, account, users)


async def authorize(
    db, payment: PaymentTransaction, *, event_id: str | None = None, delta: int = 0
):
    payload = {
        "event_id": event_id or str(uuid4()),
        "provider_payment_id": payment.provider_payment_id,
        "event_type": "authorization.succeeded",
        "amount_minor": payment.card_amount_minor + delta,
        "currency": payment.currency,
    }
    raw, signature = sign_fake_webhook(payload)
    return await process_webhook(
        db, provider=FakePaymentProvider(), raw_body=raw, signature=signature
    )


async def reserve_and_pay(domain: Domain, *, user_index: int = 0):
    user = domain.users[user_index]
    async with SessionFactory() as db:
        reservation = await create_reservation(db, station_id=domain.station.id, user_id=user.id)
        payment_response = await create_payment(
            db,
            user=user,
            payload=PaymentCreate(
                reservation_id=reservation.reservation_id,
                amount_minor=1000,
                payment_method="fake",
            ),
            idempotency_key=f"test-{uuid4()}",
            provider=FakePaymentProvider(),
        )
        payment = await db.get(PaymentTransaction, payment_response.payment_id)
        assert payment is not None
        assert payment.provider_account_id == domain.account.id
        assert payment.provider_merchant_id == domain.account.external_merchant_id
        return reservation, payment


@pytest.mark.asyncio
async def test_duplicate_bepaid_payment_request_creates_one_hosted_checkout() -> None:
    shop_id = f"sandbox-shop-{uuid4()}"
    credential_reference = "bepaid/sandbox/test"
    domain = await make_domain(
        user_count=1,
        account_provider="bepaid",
        external_merchant_id=shop_id,
        credential_reference=credential_reference,
    )
    settings = Settings(
        secret_key="test-secret-key-that-is-at-least-32-characters",
        env="test",
        payment_provider="bepaid",
        payment_provider_mode="sandbox",
        allow_fake_payment_provider=False,
        payment_return_base_url="https://app.example.test/payments/return",
        payment_webhook_base_url="https://api.example.test/api/v1/payments/webhooks",
        bepaid_sandbox_shop_id=shop_id,
        bepaid_sandbox_secret_key="sandbox-secret",
    )
    credentials = BePaidCredentials(shop_id=shop_id, secret_key="sandbox-secret")
    credential_resolver = InMemoryPaymentCredentialResolver({credential_reference: credentials})
    checkout_token = f"checkout-token-{uuid4()}"
    attempts = 0

    def checkout(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(
            201,
            json={
                "checkout": {
                    "token": checkout_token,
                    "redirect_url": f"https://checkout.bepaid.by/v2/checkout?token={checkout_token}",
                }
            },
            headers={"X-Request-ID": "bepaid-request-one"},
        )

    user = domain.users[0]
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(checkout)
    ) as http_client:
        provider = BePaidPaymentProvider(
            account=domain.account,
            credentials=credentials,
            settings=settings,
            http_client=http_client,
        )
        async with SessionFactory() as db:
            reservation = await create_reservation(
                db, station_id=domain.station.id, user_id=user.id
            )
            payload = PaymentCreate(
                reservation_id=reservation.reservation_id,
                amount_minor=1000,
                payment_method="BANK_CARD",
            )
            resolver = PaymentAccountResolver(db, settings)
            first = await create_payment(
                db,
                user=user,
                payload=payload,
                idempotency_key="bepaid-duplicate-test",
                provider=provider,
                credential_resolver=credential_resolver,
                account_resolver=resolver,
            )
            repeated = await create_payment(
                db,
                user=user,
                payload=payload,
                idempotency_key="bepaid-duplicate-test",
                provider=provider,
                credential_resolver=credential_resolver,
                account_resolver=resolver,
            )
            stored = await db.get(PaymentTransaction, first.payment_id)
            assert stored is not None
            assert first.payment_id == repeated.payment_id
            assert first.checkout_url == repeated.checkout_url
            assert stored.status == PaymentStatus.CUSTOMER_ACTION_REQUIRED
            assert stored.status != PaymentStatus.AUTHORIZED
            assert (
                await db.scalar(
                    select(func.count(WashSession.id)).where(WashSession.payment_id == stored.id)
                )
                == 0
            )
    assert attempts == 1


@pytest.mark.asyncio
async def test_payment_binding_is_immutable_and_survives_default_change() -> None:
    domain = await make_domain(user_count=1)
    _, payment = await reserve_and_pay(domain)
    replacement_id = uuid4()
    async with SessionFactory() as db:
        replacement = PaymentProviderAccount(
            id=replacement_id,
            company_id=domain.company.id,
            provider="fake",
            provider_mode=PaymentProviderAccountMode.SANDBOX,
            external_merchant_id=f"replacement_{uuid4()}",
            credential_reference="fake/test",
            status=PaymentProviderAccountStatus.ACTIVE,
            is_default=False,
            activated_at=datetime.now(UTC),
        )
        db.add(replacement)
        await db.commit()
        await make_default_account(db, account_id=replacement.id, actor_user_id=domain.users[0].id)
        await db.commit()
        stored = await db.get(PaymentTransaction, payment.id)
        assert stored is not None
        assert stored.provider_account_id == domain.account.id

        stored.provider_account_id = replacement.id
        with pytest.raises(ValueError, match="binding is immutable"):
            await db.flush()
        await db.rollback()


@pytest.mark.asyncio
async def test_webhook_merchant_mismatch_moves_payment_to_manual_review() -> None:
    domain = await make_domain(user_count=1)
    _, payment = await reserve_and_pay(domain)
    payload = {
        "event_id": str(uuid4()),
        "provider_payment_id": payment.provider_payment_id,
        "event_type": "authorization.succeeded",
        "amount_minor": payment.card_amount_minor,
        "currency": payment.currency,
        "provider_account_id": "different_merchant",
    }
    raw, signature = sign_fake_webhook(payload)
    async with SessionFactory() as db:
        await process_webhook(db, provider=FakePaymentProvider(), raw_body=raw, signature=signature)
        stored = await db.get(PaymentTransaction, payment.id)
        assert stored is not None
        assert stored.status == PaymentStatus.MANUAL_REVIEW
        assert stored.failure_code == "webhook_account_mismatch"


@pytest.mark.asyncio
async def test_two_users_cannot_reserve_same_station() -> None:
    domain = await make_domain()

    async def reserve(user: User):
        async with SessionFactory() as db:
            return await create_reservation(db, station_id=domain.station.id, user_id=user.id)

    results = await asyncio.gather(
        *(reserve(user) for user in domain.users), return_exceptions=True
    )
    assert sum(not isinstance(result, Exception) for result in results) == 1
    assert sum(isinstance(result, ConflictError) for result in results) == 1


@pytest.mark.asyncio
async def test_expired_reservation_and_payment_idempotency_rules() -> None:
    domain = await make_domain()
    user = domain.users[0]
    async with SessionFactory() as db:
        reservation = await create_reservation(db, station_id=domain.station.id, user_id=user.id)
        stored = await db.get(StationReservation, reservation.reservation_id)
        assert stored is not None
        stored.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await db.commit()
        with pytest.raises(ConflictError, match="expired"):
            await create_payment(
                db,
                user=user,
                payload=PaymentCreate(
                    reservation_id=reservation.reservation_id,
                    amount_minor=1000,
                    payment_method="fake",
                ),
                idempotency_key="expired-reservation",
                provider=FakePaymentProvider(),
            )

    domain = await make_domain()
    user = domain.users[0]
    async with SessionFactory() as db:
        reservation = await create_reservation(db, station_id=domain.station.id, user_id=user.id)
        payload = PaymentCreate(
            reservation_id=reservation.reservation_id,
            amount_minor=1000,
            payment_method="fake",
        )
        first = await create_payment(
            db,
            user=user,
            payload=payload,
            idempotency_key="same-payload-key",
            provider=FakePaymentProvider(),
        )
        repeated = await create_payment(
            db,
            user=user,
            payload=payload,
            idempotency_key="same-payload-key",
            provider=FakePaymentProvider(),
        )
        assert repeated.payment_id == first.payment_id
        with pytest.raises(ConflictError, match="another payload"):
            await create_payment(
                db,
                user=user,
                payload=payload.model_copy(update={"amount_minor": 1500}),
                idempotency_key="same-payload-key",
                provider=FakePaymentProvider(),
            )
        with pytest.raises(ConflictError, match="not active"):
            await create_payment(
                db,
                user=user,
                payload=payload,
                idempotency_key="another-key-same-reservation",
                provider=FakePaymentProvider(),
            )


@pytest.mark.asyncio
async def test_duplicate_webhook_once_and_invalid_amount_manual_review() -> None:
    domain = await make_domain()
    _, payment = await reserve_and_pay(domain)
    event_id = str(uuid4())
    async with SessionFactory() as db:
        first = await authorize(db, payment, event_id=event_id)
        duplicate = await authorize(db, payment, event_id=event_id)
        assert not first["duplicate"] and duplicate["duplicate"]
        assert (
            await db.scalar(
                select(func.count(PaymentEvent.id)).where(
                    PaymentEvent.provider_event_id == event_id
                )
            )
            == 1
        )
        assert (
            await db.scalar(
                select(func.count(WashSession.id)).where(WashSession.payment_id == payment.id)
            )
            == 1
        )
        assert (
            await db.scalar(
                select(func.count(EquipmentCommand.id))
                .join(WashSession)
                .where(WashSession.payment_id == payment.id)
            )
            == 1
        )

    domain = await make_domain()
    _, invalid_payment = await reserve_and_pay(domain)
    async with SessionFactory() as db:
        await authorize(db, invalid_payment, delta=1)
        stored = await db.get(PaymentTransaction, invalid_payment.id)
        assert stored is not None and stored.status == PaymentStatus.MANUAL_REVIEW
        assert (
            await db.scalar(
                select(func.count(WashSession.id)).where(
                    WashSession.payment_id == invalid_payment.id
                )
            )
            == 0
        )


@pytest.mark.asyncio
async def test_provider_timeout_is_ambiguous_and_does_not_mark_payment_failed() -> None:
    domain = await make_domain(user_count=1)
    user = domain.users[0]
    async with SessionFactory() as db:
        reservation = await create_reservation(db, station_id=domain.station.id, user_id=user.id)
        with pytest.raises(DomainError) as error:
            await create_payment(
                db,
                user=user,
                payload=PaymentCreate(
                    reservation_id=reservation.reservation_id,
                    amount_minor=1000,
                    payment_method="card",
                ),
                idempotency_key=f"timeout-{uuid4()}",
                provider=TimeoutAuthorizationProvider(),
            )
        assert error.value.status_code == 503
        stored = await db.scalar(
            select(PaymentTransaction).where(
                PaymentTransaction.reservation_id == reservation.reservation_id
            )
        )
        assert stored is not None
        assert stored.status == PaymentStatus.MANUAL_REVIEW
        assert stored.failure_code == "provider_state_ambiguous"


@pytest.mark.asyncio
async def test_unverified_webhook_cannot_start_equipment() -> None:
    domain = await make_domain(user_count=1)
    _, payment = await reserve_and_pay(domain)
    payload = {
        "event_id": str(uuid4()),
        "provider_payment_id": payment.provider_payment_id,
        "event_type": "authorization.succeeded",
        "amount_minor": payment.card_amount_minor,
        "currency": payment.currency,
    }
    raw, _ = sign_fake_webhook(payload)
    async with SessionFactory() as db:
        with pytest.raises(DomainError, match="Invalid webhook signature"):
            await process_webhook(
                db,
                provider=FakePaymentProvider(),
                raw_body=raw,
                signature="invalid-signature",
            )
        stored = await db.get(PaymentTransaction, payment.id)
        assert stored is not None and stored.status == PaymentStatus.AUTHORIZATION_PENDING
        assert (
            await db.scalar(
                select(func.count(WashSession.id)).where(WashSession.payment_id == payment.id)
            )
            == 0
        )


@pytest.mark.asyncio
async def test_equipment_success_failure_capture_failure_and_access_control() -> None:
    domain = await make_domain()
    _, payment = await reserve_and_pay(domain)
    async with SessionFactory() as db:
        await authorize(db, payment)
        equipment = FakeEquipmentProvider()
        assert (
            await process_available_commands(
                db, equipment_provider=equipment, payment_provider=FakePaymentProvider()
            )
            >= 1
        )
        assert (
            await process_available_commands(
                db, equipment_provider=equipment, payment_provider=FakePaymentProvider()
            )
            == 0
        )
        stored = await db.get(PaymentTransaction, payment.id)
        command = await db.scalar(
            select(EquipmentCommand).join(WashSession).where(WashSession.payment_id == payment.id)
        )
        assert stored is not None and stored.status == PaymentStatus.PAID
        assert command is not None and command.status == EquipmentCommandStatus.EXECUTED
        with pytest.raises(ForbiddenError):
            await get_payment(db, payment_id=payment.id, user=domain.users[1])

        owner = User(phone=f"+37533{uuid4().int % 10_000_000:07d}", role=UserRole.OWNER)
        other_company = Company(name=f"Other {uuid4()}", status=CompanyStatus.ACTIVE)
        db.add_all([owner, other_company])
        await db.flush()
        db.add(CompanyUser(company_id=other_company.id, user_id=owner.id, role="OWNER"))
        await db.commit()
        with pytest.raises(ForbiddenError):
            await get_payment(db, payment_id=payment.id, user=owner)

    domain = await make_domain()
    _, busy_payment = await reserve_and_pay(domain)
    async with SessionFactory() as db:
        await authorize(db, busy_payment)
        await process_available_commands(
            db,
            equipment_provider=FakeEquipmentProvider("station_busy"),
            payment_provider=FakePaymentProvider(),
        )
        stored = await db.get(PaymentTransaction, busy_payment.id)
        assert stored is not None and stored.status == PaymentStatus.CANCELLED

    domain = await make_domain()
    _, capture_payment = await reserve_and_pay(domain)
    async with SessionFactory() as db:
        await authorize(db, capture_payment)
        await process_available_commands(
            db,
            equipment_provider=FakeEquipmentProvider(),
            payment_provider=FakePaymentProvider(capture_succeeds=False),
        )
        stored = await db.get(PaymentTransaction, capture_payment.id)
        session = await db.scalar(
            select(WashSession).where(WashSession.payment_id == capture_payment.id)
        )
        assert stored is not None and stored.status == PaymentStatus.MANUAL_REVIEW
        assert session is not None and session.status == WashSessionStatus.STARTED


@pytest.mark.asyncio
async def test_full_api_fake_flow_has_no_duplicate_side_effects() -> None:
    domain = await make_domain(user_count=1)
    user = domain.users[0]

    async def current_user_override() -> User:
        return user

    app.dependency_overrides[get_current_user] = current_user_override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            qr = await client.get(f"/api/v1/qr/{domain.qr.public_token}")
            assert qr.status_code == 200
            reservation = await client.post(f"/api/v1/stations/{domain.station.id}/reservations")
            assert reservation.status_code == 201
            payment = await client.post(
                "/api/v1/payments",
                headers={"Idempotency-Key": f"e2e-{uuid4()}"},
                json={
                    "reservation_id": reservation.json()["reservation_id"],
                    "amount_minor": 1000,
                    "payment_method": "fake",
                },
            )
            assert payment.status_code == 201
            payment_id = payment.json()["payment_id"]
            authorized = await client.post(f"/api/v1/dev/fake-payments/{payment_id}/authorize")
            assert authorized.status_code == 200
        async with SessionFactory() as db:
            assert (
                await process_available_commands(
                    db,
                    equipment_provider=FakeEquipmentProvider(),
                    payment_provider=FakePaymentProvider(),
                )
                >= 1
            )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            final_payment = await client.get(f"/api/v1/payments/{payment_id}")
            assert final_payment.json()["status"] == "PAID"
        async with SessionFactory() as db:
            session = await db.scalar(
                select(WashSession).where(WashSession.payment_id == payment_id)
            )
            assert session is not None
            assert session.status == WashSessionStatus.STARTED
            assert (
                await db.scalar(
                    select(func.count(StationReservation.id)).where(
                        StationReservation.station_id == domain.station.id
                    )
                )
                == 1
            )
            assert (
                await db.scalar(
                    select(func.count(PaymentTransaction.id)).where(
                        PaymentTransaction.id == payment_id
                    )
                )
                == 1
            )
            assert (
                await db.scalar(
                    select(func.count(PaymentEvent.id)).where(PaymentEvent.payment_id == payment_id)
                )
                == 1
            )
            assert (
                await db.scalar(
                    select(func.count(WashSession.id)).where(WashSession.payment_id == payment_id)
                )
                == 1
            )
            assert (
                await db.scalar(
                    select(func.count(EquipmentCommand.id)).where(
                        EquipmentCommand.wash_session_id == session.id
                    )
                )
                == 1
            )
    finally:
        app.dependency_overrides.clear()
