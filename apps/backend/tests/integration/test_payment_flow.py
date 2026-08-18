import asyncio
import base64
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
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
from app.modules.equipment.models import (
    EquipmentCommand,
    EquipmentCommandStatus,
    EquipmentCommandType,
)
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
from app.modules.payments.webhook_router import get_bepaid_webhook_credential_resolver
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
        bepaid_sandbox_public_key="test-only-public-key",
    )
    credentials = BePaidCredentials(
        shop_id=shop_id,
        secret_key="sandbox-secret",
        webhook_public_key="test-only-public-key",
    )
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


@dataclass
class BePaidWebhookContext:
    domain: Domain
    payment_id: UUID
    credentials: BePaidCredentials
    resolver: InMemoryPaymentCredentialResolver
    private_key: rsa.RSAPrivateKey
    transaction_uid: str


async def make_bepaid_webhook_context() -> BePaidWebhookContext:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = (
        private_key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("ascii")
    )
    shop_id = f"sandbox-webhook-shop-{uuid4()}"
    credential_reference = f"bepaid/sandbox/{uuid4()}"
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
        bepaid_sandbox_secret_key="sandbox-webhook-secret",
        bepaid_sandbox_public_key=public_key,
    )
    credentials = BePaidCredentials(
        shop_id=shop_id,
        secret_key="sandbox-webhook-secret",
        webhook_public_key=public_key,
    )
    resolver = InMemoryPaymentCredentialResolver({credential_reference: credentials})
    token = f"checkout-{uuid4()}"

    def checkout(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            201,
            json={
                "checkout": {
                    "token": token,
                    "redirect_url": f"https://checkout.bepaid.by/v2/checkout?token={token}",
                }
            },
        )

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
                db, station_id=domain.station.id, user_id=domain.users[0].id
            )
            response = await create_payment(
                db,
                user=domain.users[0],
                payload=PaymentCreate(
                    reservation_id=reservation.reservation_id,
                    amount_minor=1000,
                    payment_method="BANK_CARD",
                ),
                idempotency_key=f"bepaid-webhook-{uuid4()}",
                provider=provider,
                credential_resolver=resolver,
                account_resolver=PaymentAccountResolver(db, settings),
            )
    return BePaidWebhookContext(
        domain=domain,
        payment_id=response.payment_id,
        credentials=credentials,
        resolver=resolver,
        private_key=private_key,
        transaction_uid=str(uuid4()),
    )


def bepaid_webhook_body(
    context: BePaidWebhookContext,
    *,
    indent: int | None = None,
    **overrides: object,
) -> bytes:
    transaction: dict[str, object] = {
        "uid": context.transaction_uid,
        "type": "authorization",
        "status": "successful",
        "tracking_id": str(context.payment_id),
        "amount": 1000,
        "currency": "BYN",
        "test": True,
        "credit_card": {
            "holder": "SENSITIVE HOLDER",
            "bin": "401200",
            "token": "sensitive-card-token",
        },
        "customer": {"email": "sensitive@example.test", "device_id": "device-secret"},
        "billing_address": {"address": "Sensitive street"},
    }
    transaction.update(overrides)
    if indent is None:
        return json.dumps({"transaction": transaction}, separators=(",", ":")).encode()
    return json.dumps({"transaction": transaction}, indent=indent).encode()


def bepaid_signature(private_key: rsa.RSAPrivateKey, raw_body: bytes) -> str:
    return base64.b64encode(private_key.sign(raw_body, padding.PKCS1v15(), hashes.SHA256())).decode(
        "ascii"
    )


async def post_bepaid_webhook(
    context: BePaidWebhookContext,
    raw_body: bytes,
    *,
    credentials: BePaidCredentials | None = None,
    resolver: InMemoryPaymentCredentialResolver | None = None,
    private_key: rsa.RSAPrivateKey | None = None,
    secret: str | None = None,
    signature: str | None = None,
    include_signature: bool = True,
    include_authorization: bool = True,
) -> httpx.Response:
    selected_credentials = credentials or context.credentials
    selected_resolver = resolver or context.resolver
    selected_private_key = private_key or context.private_key
    basic = base64.b64encode(
        (
            f"{selected_credentials.shop_id}:"
            f"{secret or selected_credentials.secret_key.get_secret_value()}"
        ).encode()
    ).decode()
    headers = {"Content-Type": "application/json"}
    if include_authorization:
        headers["Authorization"] = f"Basic {basic}"
    if include_signature:
        headers["Content-Signature"] = signature or bepaid_signature(selected_private_key, raw_body)
    app.dependency_overrides[get_bepaid_webhook_credential_resolver] = lambda: selected_resolver
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.post(
                "/api/v1/payments/webhooks/bepaid", content=raw_body, headers=headers
            )
    finally:
        app.dependency_overrides.pop(get_bepaid_webhook_credential_resolver, None)


@pytest.mark.asyncio
async def test_trusted_bepaid_authorization_is_idempotent_and_sanitized(
    capsys: pytest.CaptureFixture[str],
) -> None:
    context = await make_bepaid_webhook_context()
    raw_body = bepaid_webhook_body(context)

    responses = [await post_bepaid_webhook(context, raw_body) for _ in range(10)]

    assert all(response.status_code == 200 for response in responses)
    assert responses[0].json()["duplicate"] is False
    assert all(response.json()["duplicate"] is True for response in responses[1:])
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None
        assert payment.authorized_at is not None
        assert payment.status == PaymentStatus.EQUIPMENT_START_PENDING
        assert payment.provider_transaction_id == context.transaction_uid
        events = list(
            (
                await db.scalars(
                    select(PaymentEvent).where(PaymentEvent.payment_id == context.payment_id)
                )
            ).all()
        )
        assert len(events) == 1
        assert events[0].signature_valid
        stored = json.dumps(events[0].raw_payload)
        assert "raw_body_sha256" in stored
        for sensitive in (
            "SENSITIVE HOLDER",
            "401200",
            "sensitive-card-token",
            "sensitive@example.test",
            "device-secret",
            "Sensitive street",
        ):
            assert sensitive not in stored
        assert (
            await db.scalar(
                select(func.count(WashSession.id)).where(
                    WashSession.payment_id == context.payment_id
                )
            )
            == 1
        )
        assert (
            await db.scalar(
                select(func.count(EquipmentCommand.id))
                .join(WashSession)
                .where(
                    WashSession.payment_id == context.payment_id,
                    EquipmentCommand.command_type == EquipmentCommandType.START_SESSION,
                )
            )
            == 1
        )
    output = capsys.readouterr().out + capsys.readouterr().err
    assert "sensitive-card-token" not in output
    assert "SENSITIVE HOLDER" not in output


@pytest.mark.asyncio
async def test_invalid_basic_or_signature_never_authorizes() -> None:
    context = await make_bepaid_webhook_context()
    raw_body = bepaid_webhook_body(context)

    wrong_secret = await post_bepaid_webhook(context, raw_body, secret="wrong-secret")
    invalid_signature = await post_bepaid_webhook(context, raw_body, signature="invalid%%")
    missing_signature = await post_bepaid_webhook(context, raw_body, include_signature=False)
    missing_authorization = await post_bepaid_webhook(
        context, raw_body, include_authorization=False
    )
    signed_malformed = await post_bepaid_webhook(context, b"not-json")
    async with SessionFactory() as db:
        account = await db.get(PaymentProviderAccount, context.domain.account.id)
        assert account is not None
        account.status = PaymentProviderAccountStatus.SUSPENDED
        await db.commit()
    inactive_account = await post_bepaid_webhook(context, raw_body)

    for response in (
        wrong_secret,
        invalid_signature,
        missing_signature,
        missing_authorization,
        inactive_account,
    ):
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "webhook_authentication_failed"
    assert signed_malformed.status_code == 422
    assert signed_malformed.json()["error"]["code"] == "invalid_webhook"
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None
        assert payment.status == PaymentStatus.CUSTOMER_ACTION_REQUIRED
        assert (
            await db.scalar(
                select(func.count(PaymentEvent.id)).where(
                    PaymentEvent.payment_id == context.payment_id
                )
            )
            == 0
        )
        assert (
            await db.scalar(
                select(func.count(WashSession.id)).where(
                    WashSession.payment_id == context.payment_id
                )
            )
            == 0
        )


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"amount": 1001}, "webhook_amount_mismatch"),
        ({"currency": "USD"}, "webhook_currency_mismatch"),
        ({"test": False}, "webhook_environment_mismatch"),
    ],
)
@pytest.mark.asyncio
async def test_signed_identity_mismatch_moves_to_manual_review(
    overrides: dict[str, object], reason: str
) -> None:
    context = await make_bepaid_webhook_context()

    response = await post_bepaid_webhook(context, bepaid_webhook_body(context, **overrides))

    assert response.status_code == 200
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None
        assert payment.status == PaymentStatus.MANUAL_REVIEW
        assert payment.failure_code == reason
        assert (
            await db.scalar(
                select(func.count(WashSession.id)).where(
                    WashSession.payment_id == context.payment_id
                )
            )
            == 0
        )


@pytest.mark.parametrize(
    ("overrides", "expected_status"),
    [
        ({"tracking_id": str(uuid4())}, PaymentStatus.CUSTOMER_ACTION_REQUIRED),
        ({"type": "payment"}, PaymentStatus.CUSTOMER_ACTION_REQUIRED),
        ({"status": "failed"}, PaymentStatus.FAILED),
        ({"status": "incomplete"}, PaymentStatus.CUSTOMER_ACTION_REQUIRED),
        ({"status": "future_status"}, PaymentStatus.CUSTOMER_ACTION_REQUIRED),
    ],
)
@pytest.mark.asyncio
async def test_non_successful_or_unmatched_notification_never_starts_equipment(
    overrides: dict[str, object], expected_status: PaymentStatus
) -> None:
    context = await make_bepaid_webhook_context()

    response = await post_bepaid_webhook(context, bepaid_webhook_body(context, **overrides))

    assert response.status_code == 200
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None
        assert payment.status == expected_status
        assert (
            await db.scalar(
                select(func.count(WashSession.id)).where(
                    WashSession.payment_id == context.payment_id
                )
            )
            == 0
        )


@pytest.mark.asyncio
async def test_authenticated_cross_account_webhook_moves_payment_to_manual_review() -> None:
    payment_context = await make_bepaid_webhook_context()
    other_context = await make_bepaid_webhook_context()
    combined_resolver = InMemoryPaymentCredentialResolver(
        {
            payment_context.domain.account.credential_reference: payment_context.credentials,
            other_context.domain.account.credential_reference: other_context.credentials,
        }
    )
    raw_body = bepaid_webhook_body(payment_context)

    response = await post_bepaid_webhook(
        payment_context,
        raw_body,
        credentials=other_context.credentials,
        resolver=combined_resolver,
        private_key=other_context.private_key,
    )

    assert response.status_code == 200
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, payment_context.payment_id)
        assert payment is not None
        assert payment.status == PaymentStatus.MANUAL_REVIEW
        assert payment.failure_code == "webhook_account_mismatch"


@pytest.mark.asyncio
async def test_semantic_duplicate_with_different_bytes_has_one_business_effect() -> None:
    context = await make_bepaid_webhook_context()
    compact = bepaid_webhook_body(context)
    formatted = bepaid_webhook_body(context, indent=2)

    first = await post_bepaid_webhook(context, compact)
    second = await post_bepaid_webhook(context, formatted)

    assert first.status_code == second.status_code == 200
    assert first.json()["duplicate"] is False
    assert second.json()["duplicate"] is False
    async with SessionFactory() as db:
        assert (
            await db.scalar(
                select(func.count(PaymentEvent.id)).where(
                    PaymentEvent.payment_id == context.payment_id
                )
            )
            == 2
        )
        assert (
            await db.scalar(
                select(func.count(WashSession.id)).where(
                    WashSession.payment_id == context.payment_id
                )
            )
            == 1
        )


@pytest.mark.asyncio
async def test_bound_provider_transaction_uid_cannot_change() -> None:
    context = await make_bepaid_webhook_context()
    assert (await post_bepaid_webhook(context, bepaid_webhook_body(context))).status_code == 200

    response = await post_bepaid_webhook(context, bepaid_webhook_body(context, uid=str(uuid4())))

    assert response.status_code == 200
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None
        assert payment.provider_transaction_id == context.transaction_uid
        assert payment.status == PaymentStatus.MANUAL_REVIEW
        assert payment.failure_code == "webhook_transaction_conflict"


@pytest.mark.asyncio
async def test_paid_payment_cannot_reverse_to_authorized() -> None:
    context = await make_bepaid_webhook_context()
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None
        payment.status = PaymentStatus.PAID
        await db.commit()

    response = await post_bepaid_webhook(context, bepaid_webhook_body(context))

    assert response.status_code == 200
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None
        assert payment.status == PaymentStatus.PAID
        assert (
            await db.scalar(
                select(func.count(WashSession.id)).where(
                    WashSession.payment_id == context.payment_id
                )
            )
            == 0
        )


@pytest.mark.asyncio
async def test_bepaid_webhook_endpoint_rejects_content_type_and_declared_size() -> None:
    context = await make_bepaid_webhook_context()
    raw_body = bepaid_webhook_body(context)
    app.dependency_overrides[get_bepaid_webhook_credential_resolver] = lambda: context.resolver
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            wrong_type = await client.post(
                "/api/v1/payments/webhooks/bepaid",
                content=raw_body,
                headers={"Content-Type": "text/plain"},
            )
            too_large = await client.post(
                "/api/v1/payments/webhooks/bepaid",
                content=raw_body,
                headers={"Content-Type": "application/json", "Content-Length": "999999"},
            )
    finally:
        app.dependency_overrides.pop(get_bepaid_webhook_credential_resolver, None)
    assert wrong_type.status_code == 415
    assert too_large.status_code == 413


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
