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
from app.integrations.equipment.base import EquipmentExecutionOutcome
from app.integrations.equipment.fake import FakeEquipmentProvider
from app.integrations.payment_provider.base import (
    AuthorizationResult,
    ProviderOperationState,
    ProviderOperationTransaction,
)
from app.integrations.payment_provider.bepaid import BePaidPaymentProvider
from app.integrations.payment_provider.errors import ProviderTimeoutError
from app.integrations.payment_provider.fake import FakePaymentProvider, sign_fake_webhook
from app.integrations.payment_provider.http import PaymentHttpClient
from app.main import app
from app.modules.audit.models import AuditLog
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
from app.modules.equipment.processor import process_available_commands, process_next_command
from app.modules.payment_accounts.credentials import (
    BePaidCredentials,
    InMemoryPaymentCredentialResolver,
    get_payment_credential_resolver,
)
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payment_accounts.resolver import PaymentAccountResolver
from app.modules.payment_accounts.service import make_default_account
from app.modules.payments.models import (
    PaymentEvent,
    PaymentProviderOperation,
    PaymentProviderOperationStatus,
    PaymentProviderOperationType,
    PaymentReconciliationStatus,
    PaymentStatus,
    PaymentTransaction,
    Refund,
    RefundReasonCode,
    RefundStatus,
)
from app.modules.payments.provider_operations import (
    PaymentSettlementProcessor,
    enqueue_provider_operation,
    execute_capture,
    execute_void,
    provider_operation_request_id,
    refund_provider_reason,
)
from app.modules.payments.reconciliation import PaymentReconciliationProcessor
from app.modules.payments.refund_service import (
    cancel_refund,
    create_full_refund,
    refundable_amount,
)
from app.modules.payments.schemas import PaymentCreate, RefundCreate
from app.modules.payments.service import create_payment, get_payment
from app.modules.payments.state_machine import PaymentStateMachine
from app.modules.payments.webhook_router import get_bepaid_webhook_credential_resolver
from app.modules.payments.webhook_service import process_webhook
from app.modules.reservations.models import StationReservation
from app.modules.reservations.service import create_reservation
from app.modules.subscriptions.models import (
    SubscriptionPlan,
    SubscriptionPlanCarWash,
    SubscriptionPlanCode,
)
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
        free_plan = await db.scalar(
            select(SubscriptionPlan).where(SubscriptionPlan.code == SubscriptionPlanCode.FREE)
        )
        assert free_plan is not None
        db.add(SubscriptionPlanCarWash(plan_id=free_plan.id, car_wash_id=wash.id))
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
    settings: Settings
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
        settings=settings,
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
async def test_equipment_success_and_failure_defer_settlement_and_enforce_access() -> None:
    domain = await make_domain()
    _, payment = await reserve_and_pay(domain)
    async with SessionFactory() as db:
        await authorize(db, payment)
        equipment = FakeEquipmentProvider()
        assert await process_available_commands(db, equipment_provider=equipment) >= 1
        assert await process_available_commands(db, equipment_provider=equipment) == 0
        stored = await db.get(PaymentTransaction, payment.id)
        command = await db.scalar(
            select(EquipmentCommand).join(WashSession).where(WashSession.payment_id == payment.id)
        )
        assert stored is not None and stored.status == PaymentStatus.CAPTURE_PENDING
        assert command is not None and command.status == EquipmentCommandStatus.EXECUTED
        operation = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.payment_id == payment.id
            )
        )
        assert operation is not None
        assert operation.operation_type == PaymentProviderOperationType.CAPTURE
        assert operation.status == PaymentProviderOperationStatus.PENDING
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
        )
        stored = await db.get(PaymentTransaction, busy_payment.id)
        assert stored is not None and stored.status == PaymentStatus.CANCEL_PENDING
        operation = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.payment_id == busy_payment.id
            )
        )
        assert operation is not None
        assert operation.operation_type == PaymentProviderOperationType.VOID

    domain = await make_domain()
    _, capture_payment = await reserve_and_pay(domain)
    async with SessionFactory() as db:
        await authorize(db, capture_payment)
        await process_available_commands(
            db,
            equipment_provider=FakeEquipmentProvider(),
        )
        stored = await db.get(PaymentTransaction, capture_payment.id)
        session = await db.scalar(
            select(WashSession).where(WashSession.payment_id == capture_payment.id)
        )
        assert stored is not None and stored.status == PaymentStatus.CAPTURE_PENDING
        assert session is not None and session.status == WashSessionStatus.STARTED


@pytest.mark.asyncio
async def test_retryable_and_unknown_equipment_results_do_not_guess_settlement() -> None:
    retryable_domain = await make_domain()
    _, retryable_payment = await reserve_and_pay(retryable_domain)
    async with SessionFactory() as db:
        await authorize(db, retryable_payment)
        await process_available_commands(
            db, equipment_provider=FakeEquipmentProvider("gateway_unavailable")
        )
        payment = await db.get(PaymentTransaction, retryable_payment.id)
        command = await db.scalar(
            select(EquipmentCommand)
            .join(WashSession)
            .where(WashSession.payment_id == retryable_payment.id)
        )
        count = await db.scalar(
            select(func.count(PaymentProviderOperation.id)).where(
                PaymentProviderOperation.payment_id == retryable_payment.id
            )
        )
        assert payment is not None and payment.status == PaymentStatus.EQUIPMENT_START_PENDING
        assert command is not None and command.status == EquipmentCommandStatus.PENDING
        assert command.execution_outcome == EquipmentExecutionOutcome.RETRYABLE_NOT_EXECUTED
        assert count == 0

    unknown_domain = await make_domain()
    _, unknown_payment = await reserve_and_pay(unknown_domain)
    async with SessionFactory() as db:
        await authorize(db, unknown_payment)
        await process_available_commands(
            db, equipment_provider=FakeEquipmentProvider("acknowledgement_lost")
        )
        payment = await db.get(PaymentTransaction, unknown_payment.id)
        session = await db.scalar(
            select(WashSession).where(WashSession.payment_id == unknown_payment.id)
        )
        command = await db.scalar(
            select(EquipmentCommand)
            .join(WashSession)
            .where(WashSession.payment_id == unknown_payment.id)
        )
        count = await db.scalar(
            select(func.count(PaymentProviderOperation.id)).where(
                PaymentProviderOperation.payment_id == unknown_payment.id
            )
        )
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert session is not None and session.status == WashSessionStatus.RECONCILIATION_REQUIRED
        assert command is not None
        assert command.execution_outcome == EquipmentExecutionOutcome.UNKNOWN_EXECUTION_STATE
        assert count == 0


@pytest.mark.asyncio
async def test_already_executed_enqueues_one_capture_and_duplicate_processing_is_safe() -> None:
    domain = await make_domain()
    _, detached_payment = await reserve_and_pay(domain)
    provider = FakeEquipmentProvider("acknowledgement_lost")
    async with SessionFactory() as db:
        await authorize(db, detached_payment)
        command = await db.scalar(
            select(EquipmentCommand)
            .join(WashSession)
            .where(WashSession.payment_id == detached_payment.id)
        )
        assert command is not None
        command_id = command.id
        await provider.execute_start(command.payload)
        await db.rollback()
        assert await process_next_command(db, equipment_provider=provider, command_id=command_id)
        assert not await process_next_command(
            db, equipment_provider=provider, command_id=command_id
        )
        operations = list(
            (
                await db.scalars(
                    select(PaymentProviderOperation).where(
                        PaymentProviderOperation.payment_id == detached_payment.id
                    )
                )
            ).all()
        )
        assert command.execution_outcome == EquipmentExecutionOutcome.ALREADY_EXECUTED
        assert len(operations) == 1
        assert operations[0].operation_type == PaymentProviderOperationType.CAPTURE


@pytest.mark.parametrize(
    ("scenario", "operation_type", "final_payment", "final_session"),
    [
        (
            "success",
            PaymentProviderOperationType.CAPTURE,
            PaymentStatus.PAID,
            WashSessionStatus.STARTED,
        ),
        (
            "station_busy",
            PaymentProviderOperationType.VOID,
            PaymentStatus.CANCELLED,
            WashSessionStatus.START_FAILED,
        ),
    ],
)
@pytest.mark.asyncio
async def test_fake_equipment_to_settlement_end_to_end(
    scenario: str,
    operation_type: PaymentProviderOperationType,
    final_payment: PaymentStatus,
    final_session: WashSessionStatus,
) -> None:
    domain = await make_domain()
    _, detached_payment = await reserve_and_pay(domain)
    async with SessionFactory() as db:
        await authorize(db, detached_payment)
        await process_available_commands(
            db,
            equipment_provider=FakeEquipmentProvider(scenario),  # type: ignore[arg-type]
        )
        operation = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.payment_id == detached_payment.id
            )
        )
        assert operation is not None and operation.operation_type == operation_type
        assert operation.status == PaymentProviderOperationStatus.PENDING
        operation_id = operation.id
        await db.rollback()
        assert await PaymentSettlementProcessor(
            db,
            credential_resolver=get_payment_credential_resolver(),
            operation_id=operation_id,
        ).process_next()
        payment = await db.get(PaymentTransaction, detached_payment.id)
        session = await db.scalar(
            select(WashSession).where(WashSession.payment_id == detached_payment.id)
        )
        assert payment is not None and payment.status == final_payment
        assert session is not None and session.status == final_session
        await db.refresh(operation)
        assert operation.status == PaymentProviderOperationStatus.SUCCEEDED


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
                )
                >= 1
            )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            final_payment = await client.get(f"/api/v1/payments/{payment_id}")
            assert final_payment.json()["status"] == "CAPTURE_PENDING"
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


async def prepare_bepaid_operation(
    context: BePaidWebhookContext,
    operation_type: PaymentProviderOperationType,
    *,
    trusted_authorization: bool = True,
) -> None:
    if trusted_authorization:
        response = await post_bepaid_webhook(context, bepaid_webhook_body(context))
        assert response.status_code == 200
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None
        if not trusted_authorization:
            PaymentStateMachine.transition(
                payment,
                expected_status=PaymentStatus.CUSTOMER_ACTION_REQUIRED,
                new_status=PaymentStatus.AUTHORIZED,
                db=db,
            )
            PaymentStateMachine.transition(
                payment,
                expected_status=PaymentStatus.AUTHORIZED,
                new_status=PaymentStatus.EQUIPMENT_START_PENDING,
                db=db,
            )
        if operation_type == PaymentProviderOperationType.CAPTURE:
            PaymentStateMachine.transition(
                payment,
                expected_status=PaymentStatus.EQUIPMENT_START_PENDING,
                new_status=PaymentStatus.EQUIPMENT_STARTED,
                db=db,
            )
            PaymentStateMachine.transition(
                payment,
                expected_status=PaymentStatus.EQUIPMENT_STARTED,
                new_status=PaymentStatus.CAPTURE_PENDING,
                db=db,
            )
        else:
            PaymentStateMachine.transition(
                payment,
                expected_status=PaymentStatus.EQUIPMENT_START_PENDING,
                new_status=PaymentStatus.CANCEL_PENDING,
                db=db,
            )
        await db.commit()


def successful_operation_handler(
    operation_type: PaymentProviderOperationType,
    *,
    request_ids: list[str] | None = None,
):
    operation_uid = str(uuid4())

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)["request"]
        if request_ids is not None:
            request_ids.append(request.headers["RequestID"])
        return httpx.Response(
            200,
            json={
                "transaction": {
                    "uid": operation_uid,
                    "type": operation_type.value.lower(),
                    "status": "successful",
                    "parent_uid": body["parent_uid"],
                    "amount": body["amount"],
                    "currency": "BYN",
                    "tracking_id": body["tracking_id"],
                    "test": True,
                    "code": "S.0000",
                }
            },
        )

    return handler


async def execute_bepaid_operation(
    db,
    context: BePaidWebhookContext,
    operation_type: PaymentProviderOperationType,
    http_client: PaymentHttpClient,
) -> PaymentProviderOperation:
    function = (
        execute_capture if operation_type == PaymentProviderOperationType.CAPTURE else execute_void
    )
    return await function(
        db,
        payment_id=context.payment_id,
        credential_resolver=context.resolver,
        settings=context.settings,
        http_client=http_client,
    )


@pytest.mark.parametrize(
    ("operation_type", "expected_payment_status", "audit_suffix"),
    [
        (PaymentProviderOperationType.CAPTURE, PaymentStatus.PAID, "capture"),
        (PaymentProviderOperationType.VOID, PaymentStatus.CANCELLED, "void"),
    ],
)
@pytest.mark.asyncio
async def test_bepaid_operation_is_durable_idempotent_and_transitions_via_state_machine(
    operation_type: PaymentProviderOperationType,
    expected_payment_status: PaymentStatus,
    audit_suffix: str,
) -> None:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, operation_type)
    request_ids: list[str] = []
    async with PaymentHttpClient(
        settings=context.settings,
        transport=httpx.MockTransport(
            successful_operation_handler(operation_type, request_ids=request_ids)
        ),
    ) as http_client:
        for _ in range(10):
            async with SessionFactory() as db:
                operation = await execute_bepaid_operation(db, context, operation_type, http_client)

    expected_request_id = provider_operation_request_id(context.payment_id, operation_type)
    assert request_ids == [expected_request_id]
    assert operation.request_id == expected_request_id
    assert operation.status == PaymentProviderOperationStatus.SUCCEEDED
    assert operation.attempt_count == 1
    assert operation.provider_operation_id is not None
    opposite = (
        execute_void if operation_type == PaymentProviderOperationType.CAPTURE else execute_capture
    )
    async with SessionFactory() as db:
        with pytest.raises(ConflictError, match="different financial operation"):
            await opposite(
                db,
                payment_id=context.payment_id,
                credential_resolver=context.resolver,
                settings=context.settings,
            )
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None and payment.status == expected_payment_status
        stored = list(
            (
                await db.scalars(
                    select(PaymentProviderOperation).where(
                        PaymentProviderOperation.payment_id == context.payment_id
                    )
                )
            ).all()
        )
        assert len(stored) == 1
        events = set(
            (
                await db.scalars(
                    select(AuditLog.event_type).where(AuditLog.entity_id == operation.id)
                )
            ).all()
        )
        assert f"payment_{audit_suffix}_requested" in events
        assert f"payment_{audit_suffix}_succeeded" in events


@pytest.mark.parametrize(
    "operation_type",
    [PaymentProviderOperationType.CAPTURE, PaymentProviderOperationType.VOID],
)
@pytest.mark.asyncio
async def test_unknown_operation_survives_restart_and_retries_same_request_id(
    operation_type: PaymentProviderOperationType,
) -> None:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, operation_type)
    request_ids: list[str] = []
    no_retry_settings = context.settings.model_copy(update={"payment_max_retries": 0})

    def timeout(request: httpx.Request) -> httpx.Response:
        request_ids.append(request.headers["RequestID"])
        raise httpx.ReadTimeout("response lost", request=request)

    async with PaymentHttpClient(
        settings=no_retry_settings, transport=httpx.MockTransport(timeout)
    ) as first_client:
        async with SessionFactory() as db:
            first = await execute_bepaid_operation(db, context, operation_type, first_client)
    assert first.status == PaymentProviderOperationStatus.UNKNOWN
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        expected_pending = (
            PaymentStatus.CAPTURE_PENDING
            if operation_type == PaymentProviderOperationType.CAPTURE
            else PaymentStatus.CANCEL_PENDING
        )
        assert payment is not None and payment.status == expected_pending

    async with PaymentHttpClient(
        settings=no_retry_settings,
        transport=httpx.MockTransport(
            successful_operation_handler(operation_type, request_ids=request_ids)
        ),
    ) as restarted_client:
        async with SessionFactory() as restarted_db:
            retried = await execute_bepaid_operation(
                restarted_db, context, operation_type, restarted_client
            )
    assert retried.status == PaymentProviderOperationStatus.SUCCEEDED
    assert retried.attempt_count == 2
    assert request_ids == [retried.request_id, retried.request_id]


@pytest.mark.asyncio
async def test_crash_after_provider_success_recovers_lease_with_immutable_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, PaymentProviderOperationType.CAPTURE)
    async with SessionFactory() as db:
        async with db.begin():
            payment = await db.scalar(
                select(PaymentTransaction)
                .where(PaymentTransaction.id == context.payment_id)
                .with_for_update()
            )
            assert payment is not None
            operation = await enqueue_provider_operation(
                db,
                payment=payment,
                operation_type=PaymentProviderOperationType.CAPTURE,
            )

    calls: list[tuple[str, str, int, str, str]] = []
    active_db = None

    class RecordingProvider(FakePaymentProvider):
        async def capture(
            self,
            *,
            provider_transaction_id: str,
            amount_minor: int,
            currency: str,
            tracking_id: str,
            request_id: str,
        ):
            assert active_db is not None and not active_db.in_transaction()
            calls.append(
                (
                    provider_transaction_id,
                    tracking_id,
                    amount_minor,
                    currency,
                    request_id,
                )
            )
            return await super().capture(
                provider_transaction_id=provider_transaction_id,
                amount_minor=amount_minor,
                currency=currency,
                tracking_id=tracking_id,
                request_id=request_id,
            )

    recording_provider = RecordingProvider()

    async def provider_factory(*args, **kwargs):
        return recording_provider

    monkeypatch.setattr(
        "app.modules.payments.provider_operations.get_payment_provider_for_account",
        provider_factory,
    )

    async def crash() -> None:
        raise RuntimeError("simulated worker crash")

    with pytest.raises(RuntimeError, match="simulated worker crash"):
        async with SessionFactory() as db:
            active_db = db
            await PaymentSettlementProcessor(
                db,
                credential_resolver=context.resolver,
                settings=context.settings,
                operation_id=operation.id,
            ).process_next(after_provider_call=crash)

    async with SessionFactory() as db:
        async with db.begin():
            stored = await db.scalar(
                select(PaymentProviderOperation)
                .where(PaymentProviderOperation.id == operation.id)
                .with_for_update()
            )
            assert stored is not None
            assert stored.status == PaymentProviderOperationStatus.PROCESSING
            stored.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)

    async with SessionFactory() as db:
        active_db = db
        assert await PaymentSettlementProcessor(
            db,
            credential_resolver=context.resolver,
            settings=context.settings,
            operation_id=operation.id,
        ).process_next()
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == PaymentStatus.PAID
        assert stored is not None and stored.status == PaymentProviderOperationStatus.SUCCEEDED
        assert stored.attempt_count == 2

    assert len(calls) == 2
    assert calls[0] == calls[1]
    assert calls[0][-1] == operation.request_id


@pytest.mark.parametrize("retry_limit_reached", [False, True])
@pytest.mark.asyncio
async def test_unsafe_or_exhausted_settlement_is_not_resent(
    retry_limit_reached: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, PaymentProviderOperationType.CAPTURE)
    settings = context.settings.model_copy(
        update={
            "payment_settlement_max_attempts": 2,
            "payment_settlement_idempotency_safety_seconds": 60,
        }
    )
    async with SessionFactory() as db:
        async with db.begin():
            payment = await db.scalar(
                select(PaymentTransaction)
                .where(PaymentTransaction.id == context.payment_id)
                .with_for_update()
            )
            assert payment is not None
            operation = await enqueue_provider_operation(
                db,
                payment=payment,
                operation_type=PaymentProviderOperationType.CAPTURE,
            )
            operation.status = PaymentProviderOperationStatus.PROCESSING
            operation.attempt_count = 2 if retry_limit_reached else 1
            operation.processing_started_at = datetime.now(UTC) - timedelta(
                seconds=30 if retry_limit_reached else 61
            )
            operation.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)

    calls = 0

    async def forbidden_factory(*args, **kwargs):
        nonlocal calls
        calls += 1
        return FakePaymentProvider()

    monkeypatch.setattr(
        "app.modules.payments.provider_operations.get_payment_provider_for_account",
        forbidden_factory,
    )
    async with SessionFactory() as db:
        assert not await PaymentSettlementProcessor(
            db,
            credential_resolver=context.resolver,
            settings=settings,
            operation_id=operation.id,
        ).process_next()
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert stored is not None and stored.status == PaymentProviderOperationStatus.UNKNOWN
        assert stored.available_at is None
    assert calls == 0


@pytest.mark.parametrize(
    ("operation_type", "expected_failure_code"),
    [
        (
            PaymentProviderOperationType.CAPTURE,
            "capture_rejected_after_service_delivery",
        ),
        (PaymentProviderOperationType.VOID, "authorization_void_rejected"),
    ],
)
@pytest.mark.asyncio
async def test_definitive_provider_rejection_goes_to_manual_review(
    operation_type: PaymentProviderOperationType, expected_failure_code: str
) -> None:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, operation_type)

    def reject(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)["request"]
        return httpx.Response(
            200,
            json={
                "transaction": {
                    "uid": str(uuid4()),
                    "type": operation_type.value.lower(),
                    "status": "failed",
                    "parent_uid": body["parent_uid"],
                    "amount": body["amount"],
                    "currency": "BYN",
                    "tracking_id": body["tracking_id"],
                    "test": True,
                    "code": "F.3001",
                }
            },
        )

    async with PaymentHttpClient(
        settings=context.settings, transport=httpx.MockTransport(reject)
    ) as client:
        async with SessionFactory() as db:
            operation = await execute_bepaid_operation(db, context, operation_type, client)
    assert operation.status == PaymentProviderOperationStatus.FAILED
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert payment.failure_code == expected_failure_code


@pytest.mark.asyncio
async def test_operation_requires_trusted_authorization_uid_and_correct_business_state() -> None:
    missing_uid = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(
        missing_uid,
        PaymentProviderOperationType.CAPTURE,
        trusted_authorization=False,
    )
    async with SessionFactory() as db:
        with pytest.raises(ConflictError, match="trusted authorization"):
            await execute_capture(
                db,
                payment_id=missing_uid.payment_id,
                credential_resolver=missing_uid.resolver,
                settings=missing_uid.settings,
            )

    before_start = await make_bepaid_webhook_context()
    response = await post_bepaid_webhook(before_start, bepaid_webhook_body(before_start))
    assert response.status_code == 200
    async with SessionFactory() as db:
        with pytest.raises(ConflictError, match="does not allow capture"):
            await execute_capture(
                db,
                payment_id=before_start.payment_id,
                credential_resolver=before_start.resolver,
                settings=before_start.settings,
            )
        with pytest.raises(ConflictError, match="does not allow void"):
            await execute_void(
                db,
                payment_id=before_start.payment_id,
                credential_resolver=before_start.resolver,
                settings=before_start.settings,
            )


@pytest.mark.parametrize(
    "account_status",
    [PaymentProviderAccountStatus.SUSPENDED, PaymentProviderAccountStatus.DISABLED],
)
@pytest.mark.asyncio
async def test_operation_rejects_inactive_bound_account(
    account_status: PaymentProviderAccountStatus,
) -> None:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, PaymentProviderOperationType.CAPTURE)
    async with SessionFactory() as db:
        account = await db.get(PaymentProviderAccount, context.domain.account.id)
        assert account is not None
        account.status = account_status
        await db.commit()
    async with SessionFactory() as db:
        with pytest.raises(ConflictError):
            await execute_capture(
                db,
                payment_id=context.payment_id,
                credential_resolver=context.resolver,
                settings=context.settings,
            )


@pytest.mark.parametrize("binding_failure", ["merchant", "production"])
@pytest.mark.asyncio
async def test_operation_rejects_changed_merchant_or_production_account(
    binding_failure: str,
) -> None:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, PaymentProviderOperationType.CAPTURE)
    async with SessionFactory() as db:
        account = await db.get(PaymentProviderAccount, context.domain.account.id)
        assert account is not None
        if binding_failure == "merchant":
            account.external_merchant_id = f"changed-{uuid4()}"
        else:
            account.provider_mode = PaymentProviderAccountMode.PRODUCTION
        await db.commit()
    async with SessionFactory() as db:
        with pytest.raises(ConflictError):
            await execute_capture(
                db,
                payment_id=context.payment_id,
                credential_resolver=context.resolver,
                settings=context.settings,
            )


@pytest.mark.asyncio
async def test_concurrent_capture_reuses_one_operation_and_request_id() -> None:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, PaymentProviderOperationType.CAPTURE)
    async with SessionFactory() as db:
        async with db.begin():
            payment = await db.scalar(
                select(PaymentTransaction)
                .where(PaymentTransaction.id == context.payment_id)
                .with_for_update()
            )
            assert payment is not None
            operation = await enqueue_provider_operation(
                db,
                payment=payment,
                operation_type=PaymentProviderOperationType.CAPTURE,
            )
    request_ids: list[str] = []
    async with PaymentHttpClient(
        settings=context.settings,
        transport=httpx.MockTransport(
            successful_operation_handler(
                PaymentProviderOperationType.CAPTURE,
                request_ids=request_ids,
            )
        ),
    ) as client:

        async def capture_once() -> bool:
            async with SessionFactory() as db:
                return await PaymentSettlementProcessor(
                    db,
                    credential_resolver=context.resolver,
                    settings=context.settings,
                    http_client=client,
                    operation_id=operation.id,
                ).process_next()

        results = await asyncio.gather(*(capture_once() for _ in range(10)))
    assert results.count(True) == 1
    assert len(set(request_ids)) == 1
    async with SessionFactory() as db:
        count = await db.scalar(
            select(func.count(PaymentProviderOperation.id)).where(
                PaymentProviderOperation.payment_id == context.payment_id
            )
        )
        assert count == 1


@pytest.mark.asyncio
async def test_concurrent_capture_and_void_cannot_both_proceed() -> None:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, PaymentProviderOperationType.CAPTURE)
    async with PaymentHttpClient(
        settings=context.settings,
        transport=httpx.MockTransport(
            successful_operation_handler(PaymentProviderOperationType.CAPTURE)
        ),
    ) as client:

        async def capture_once():
            async with SessionFactory() as db:
                return await execute_capture(
                    db,
                    payment_id=context.payment_id,
                    credential_resolver=context.resolver,
                    settings=context.settings,
                    http_client=client,
                )

        async def void_once():
            async with SessionFactory() as db:
                return await execute_void(
                    db,
                    payment_id=context.payment_id,
                    credential_resolver=context.resolver,
                    settings=context.settings,
                    http_client=client,
                )

        results = await asyncio.gather(capture_once(), void_once(), return_exceptions=True)
    assert sum(isinstance(item, PaymentProviderOperation) for item in results) == 1
    assert sum(isinstance(item, ConflictError) for item in results) == 1
    async with SessionFactory() as db:
        operations = list(
            (
                await db.scalars(
                    select(PaymentProviderOperation).where(
                        PaymentProviderOperation.payment_id == context.payment_id
                    )
                )
            ).all()
        )
        assert len(operations) == 1
        assert operations[0].operation_type == PaymentProviderOperationType.CAPTURE


def test_no_customer_capture_or_void_route_exists() -> None:
    paths = {path for route in app.routes if (path := getattr(route, "path", None))}
    assert not any(path.endswith("/capture") or path.endswith("/void") for path in paths)


class ReconciliationProvider(FakePaymentProvider):
    def __init__(self, candidates: tuple[ProviderOperationTransaction, ...]) -> None:
        super().__init__()
        self.candidates = candidates
        self.uid_queries: list[str] = []
        self.tracking_queries: list[str] = []

    async def query_operation_by_uid(
        self, *, provider_operation_id: str, request_id: str
    ) -> ProviderOperationTransaction | None:
        self.uid_queries.append(provider_operation_id)
        return next(
            (
                candidate
                for candidate in self.candidates
                if candidate.provider_operation_id == provider_operation_id
            ),
            self.candidates[0] if self.candidates else None,
        )

    async def query_operations_by_tracking_id(
        self, *, tracking_id: str, request_id: str
    ) -> tuple[ProviderOperationTransaction, ...]:
        self.tracking_queries.append(tracking_id)
        return self.candidates


async def make_unknown_reconciliation_operation(
    operation_type: PaymentProviderOperationType,
    *,
    manual_review_code: str | None = None,
    provider_operation_id: str | None = None,
) -> tuple[BePaidWebhookContext, PaymentProviderOperation]:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, operation_type)
    async with SessionFactory() as db:
        async with db.begin():
            payment = await db.scalar(
                select(PaymentTransaction)
                .where(PaymentTransaction.id == context.payment_id)
                .with_for_update()
            )
            assert payment is not None
            operation = await enqueue_provider_operation(
                db,
                payment=payment,
                operation_type=operation_type,
            )
            now = datetime.now(UTC)
            operation.status = PaymentProviderOperationStatus.UNKNOWN
            operation.available_at = None
            operation.unknown_since = now
            operation.provider_operation_id = provider_operation_id
            operation.reconciliation_status = PaymentReconciliationStatus.PENDING
            operation.next_reconciliation_at = now
            if manual_review_code is not None:
                PaymentStateMachine.transition(
                    payment,
                    expected_status=payment.status,
                    new_status=PaymentStatus.MANUAL_REVIEW,
                    db=db,
                    failure_code=manual_review_code,
                    failure_message="Review required",
                )
        return context, operation


def reconciliation_candidate(
    context: BePaidWebhookContext,
    operation: PaymentProviderOperation,
    *,
    status: ProviderOperationState = ProviderOperationState.SUCCESSFUL,
    uid: str | None = None,
    **overrides: object,
) -> ProviderOperationTransaction:
    values: dict[str, object] = {
        "provider_operation_id": uid or operation.provider_operation_id or str(uuid4()),
        "operation_type": operation.operation_type.value.lower(),
        "status": status,
        "tracking_id": operation.provider_tracking_id,
        "parent_uid": operation.parent_provider_transaction_id or "",
        "amount_minor": operation.amount_minor,
        "currency": operation.currency,
        "test": True,
        "merchant_id": context.domain.account.external_merchant_id,
    }
    values.update(overrides)
    return ProviderOperationTransaction(**values)


async def run_reconciliation_with_provider(
    monkeypatch: pytest.MonkeyPatch,
    context: BePaidWebhookContext,
    operation: PaymentProviderOperation,
    provider: ReconciliationProvider,
    *,
    settings: Settings | None = None,
) -> None:
    async def provider_factory(*args, **kwargs):
        return provider

    monkeypatch.setattr(
        "app.modules.payments.reconciliation.get_payment_provider_for_account",
        provider_factory,
    )
    async with SessionFactory() as db:
        await PaymentReconciliationProcessor(
            db,
            credential_resolver=context.resolver,
            settings=settings or context.settings,
            operation_id=operation.id,
        ).process_next()


@pytest.mark.parametrize(
    ("operation_type", "expected_status"),
    [
        (PaymentProviderOperationType.CAPTURE, PaymentStatus.PAID),
        (PaymentProviderOperationType.VOID, PaymentStatus.CANCELLED),
    ],
)
@pytest.mark.asyncio
async def test_successful_reconciliation_finalizes_payment(
    operation_type: PaymentProviderOperationType,
    expected_status: PaymentStatus,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(operation_type)
    candidate = reconciliation_candidate(context, operation)
    provider = ReconciliationProvider((candidate,))

    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)

    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == expected_status
        assert stored is not None and stored.status == PaymentProviderOperationStatus.SUCCEEDED
        assert stored.provider_operation_id == candidate.provider_operation_id
        assert stored.reconciliation_status == PaymentReconciliationStatus.RESOLVED
    assert provider.tracking_queries == [operation.provider_tracking_id]
    assert provider.uid_queries == []


@pytest.mark.parametrize(
    "operation_type",
    [PaymentProviderOperationType.CAPTURE, PaymentProviderOperationType.VOID],
)
@pytest.mark.asyncio
async def test_failed_reconciliation_moves_payment_to_manual_review(
    operation_type: PaymentProviderOperationType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(operation_type)
    provider = ReconciliationProvider(
        (reconciliation_candidate(context, operation, status=ProviderOperationState.FAILED),)
    )

    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)

    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert stored is not None and stored.status == PaymentProviderOperationStatus.FAILED
        assert stored.reconciliation_status == PaymentReconciliationStatus.RESOLVED


@pytest.mark.parametrize(
    "operation_type",
    [PaymentProviderOperationType.CAPTURE, PaymentProviderOperationType.VOID],
)
@pytest.mark.parametrize(
    "provider_state",
    [ProviderOperationState.INCOMPLETE, ProviderOperationState.UNKNOWN],
)
@pytest.mark.asyncio
async def test_nonfinal_provider_status_remains_unresolved(
    operation_type: PaymentProviderOperationType,
    provider_state: ProviderOperationState,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(operation_type)
    provider = ReconciliationProvider(
        (reconciliation_candidate(context, operation, status=provider_state),)
    )

    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)

    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        expected = (
            PaymentStatus.CAPTURE_PENDING
            if operation_type == PaymentProviderOperationType.CAPTURE
            else PaymentStatus.CANCEL_PENDING
        )
        assert payment is not None and payment.status == expected
        assert stored is not None and stored.status == PaymentProviderOperationStatus.UNKNOWN
        assert stored.reconciliation_status == PaymentReconciliationStatus.PENDING
        assert stored.next_reconciliation_at is not None
        assert stored.provider_operation_id is not None
        assert stored.available_at is None


@pytest.mark.asyncio
async def test_not_found_is_retried_then_exhausted_without_financial_post(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(
        PaymentProviderOperationType.CAPTURE
    )
    provider = ReconciliationProvider(())
    retry_settings = context.settings.model_copy(
        update={
            "payment_reconciliation_max_attempts": 2,
            "payment_reconciliation_base_backoff_seconds": 1,
        }
    )
    await run_reconciliation_with_provider(
        monkeypatch, context, operation, provider, settings=retry_settings
    )
    async with SessionFactory() as db:
        async with db.begin():
            stored = await db.get(PaymentProviderOperation, operation.id)
            assert stored is not None
            assert stored.reconciliation_status == PaymentReconciliationStatus.PENDING
            stored.next_reconciliation_at = datetime.now(UTC) - timedelta(seconds=1)
    await run_reconciliation_with_provider(
        monkeypatch, context, operation, provider, settings=retry_settings
    )

    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert payment.failure_code == "settlement_reconciliation_exhausted"
        assert stored is not None
        assert stored.reconciliation_status == PaymentReconciliationStatus.EXHAUSTED
    assert provider.tracking_queries == [operation.provider_tracking_id] * 2


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("operation_type", "payment"),
        ("tracking_id", "wrong-tracking"),
        ("parent_uid", "wrong-parent"),
        ("amount_minor", 1001),
        ("currency", "USD"),
        ("test", False),
        ("merchant_id", "wrong-shop"),
    ],
)
@pytest.mark.asyncio
async def test_uid_reconciliation_mismatch_requires_manual_review(
    field: str,
    bad_value: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = str(uuid4())
    context, operation = await make_unknown_reconciliation_operation(
        PaymentProviderOperationType.CAPTURE,
        provider_operation_id=uid,
    )
    provider = ReconciliationProvider(
        (reconciliation_candidate(context, operation, uid=uid, **{field: bad_value}),)
    )

    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)

    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert payment.failure_code == "settlement_reconciliation_mismatch"
        assert stored is not None and stored.status == PaymentProviderOperationStatus.UNKNOWN
        assert stored.reconciliation_status == PaymentReconciliationStatus.EXHAUSTED
    assert provider.uid_queries == [uid]
    assert provider.tracking_queries == []


@pytest.mark.asyncio
async def test_tracking_lookup_filters_all_results_and_never_uses_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(
        PaymentProviderOperationType.CAPTURE
    )
    wrong = reconciliation_candidate(context, operation, operation_type="payment")
    exact = reconciliation_candidate(context, operation)
    provider = ReconciliationProvider((wrong, exact))

    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)

    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == PaymentStatus.PAID
        assert stored is not None
        assert stored.provider_operation_id == exact.provider_operation_id


@pytest.mark.asyncio
async def test_zero_strict_tracking_matches_stays_unresolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(
        PaymentProviderOperationType.CAPTURE
    )
    provider = ReconciliationProvider(
        (reconciliation_candidate(context, operation, operation_type="payment"),)
    )

    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)

    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == PaymentStatus.CAPTURE_PENDING
        assert stored is not None
        assert stored.reconciliation_status == PaymentReconciliationStatus.PENDING


@pytest.mark.asyncio
async def test_two_strict_tracking_matches_are_ambiguous(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(
        PaymentProviderOperationType.CAPTURE
    )
    provider = ReconciliationProvider(
        (
            reconciliation_candidate(context, operation),
            reconciliation_candidate(context, operation),
        )
    )

    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)

    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert stored is not None
        assert stored.reconciliation_error_code == "reconciliation_ambiguous"


@pytest.mark.parametrize(
    ("operation_type", "expected_status"),
    [
        (PaymentProviderOperationType.CAPTURE, PaymentStatus.PAID),
        (PaymentProviderOperationType.VOID, PaymentStatus.CANCELLED),
    ],
)
@pytest.mark.asyncio
async def test_settlement_timeout_manual_review_can_be_repaired(
    operation_type: PaymentProviderOperationType,
    expected_status: PaymentStatus,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(
        operation_type,
        manual_review_code="settlement_outcome_unknown",
    )
    provider = ReconciliationProvider((reconciliation_candidate(context, operation),))

    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)

    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None and payment.status == expected_status
        assert payment.failure_code is None
        repaired = await db.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.entity_id == context.payment_id,
                AuditLog.event_type == "payment_reconciliation_repaired",
            )
        )
        assert repaired == 1


@pytest.mark.parametrize(
    "review_code",
    ["webhook_amount_mismatch", "equipment_execution_unknown", "webhook_merchant_mismatch"],
)
@pytest.mark.asyncio
async def test_unrelated_manual_review_cannot_be_auto_repaired(
    review_code: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(
        PaymentProviderOperationType.CAPTURE,
        manual_review_code=review_code,
    )
    provider = ReconciliationProvider((reconciliation_candidate(context, operation),))

    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)

    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert payment.failure_code == review_code
        assert stored is not None and stored.status == PaymentProviderOperationStatus.SUCCEEDED


@pytest.mark.asyncio
async def test_reconciliation_claim_is_exclusive_and_stale_lease_is_reclaimable() -> None:
    context, operation = await make_unknown_reconciliation_operation(
        PaymentProviderOperationType.CAPTURE
    )
    first_db = SessionFactory()
    second_db = SessionFactory()
    try:
        first = await PaymentReconciliationProcessor(
            first_db,
            credential_resolver=context.resolver,
            settings=context.settings,
            operation_id=operation.id,
        ).claim_next()
        assert first is not None
        assert (
            await PaymentReconciliationProcessor(
                second_db,
                credential_resolver=context.resolver,
                settings=context.settings,
                operation_id=operation.id,
            ).claim_next()
            is None
        )
        async with first_db.begin():
            stored = await first_db.get(PaymentProviderOperation, operation.id)
            assert stored is not None
            stored.reconciliation_lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        recovered = await PaymentReconciliationProcessor(
            second_db,
            credential_resolver=context.resolver,
            settings=context.settings,
            operation_id=operation.id,
        ).claim_next()
        assert recovered is not None
        assert recovered.claim_token != first.claim_token
        assert recovered.attempt == 2
    finally:
        await first_db.close()
        await second_db.close()


@pytest.mark.asyncio
async def test_crash_after_query_recovers_and_finalizes_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(
        PaymentProviderOperationType.CAPTURE
    )
    provider = ReconciliationProvider((reconciliation_candidate(context, operation),))

    async def provider_factory(*args, **kwargs):
        return provider

    monkeypatch.setattr(
        "app.modules.payments.reconciliation.get_payment_provider_for_account",
        provider_factory,
    )

    async def crash() -> None:
        raise RuntimeError("crash after read-only query")

    with pytest.raises(RuntimeError, match="crash after read-only query"):
        async with SessionFactory() as db:
            await PaymentReconciliationProcessor(
                db,
                credential_resolver=context.resolver,
                settings=context.settings,
                operation_id=operation.id,
            ).process_next(after_provider_query=crash)
    async with SessionFactory() as db:
        async with db.begin():
            stored = await db.get(PaymentProviderOperation, operation.id)
            assert stored is not None
            stored.reconciliation_lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None and payment.status == PaymentStatus.PAID
        success_events = await db.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.entity_id == operation.id,
                AuditLog.event_type == "payment_reconciliation_succeeded",
            )
        )
        assert success_events == 1
    assert len(provider.tracking_queries) == 2


@pytest.mark.parametrize("corruption", ["account", "amount"])
@pytest.mark.asyncio
async def test_corrupt_local_binding_never_queries_provider(
    corruption: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(
        PaymentProviderOperationType.CAPTURE
    )
    provider = ReconciliationProvider((reconciliation_candidate(context, operation),))
    async with SessionFactory() as db:
        async with db.begin():
            payment = await db.get(PaymentTransaction, context.payment_id)
            assert payment is not None
            if corruption == "account":
                payment.provider_merchant_id = "corrupt-shop"
            else:
                payment.amount_minor += 1
                payment.card_amount_minor += 1

    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)

    assert provider.uid_queries == []
    assert provider.tracking_queries == []
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW


@pytest.mark.asyncio
async def test_persisted_provider_operation_uid_is_immutable() -> None:
    uid = str(uuid4())
    _, operation = await make_unknown_reconciliation_operation(
        PaymentProviderOperationType.CAPTURE,
        provider_operation_id=uid,
    )
    async with SessionFactory() as db:
        async with db.begin():
            stored = await db.get(PaymentProviderOperation, operation.id)
            assert stored is not None
            stored.provider_operation_id = str(uuid4())
            with pytest.raises(ValueError, match="immutable"):
                await db.flush()


@pytest.mark.parametrize(
    ("operation_type", "expected_status"),
    [
        (PaymentProviderOperationType.CAPTURE, PaymentStatus.PAID),
        (PaymentProviderOperationType.VOID, PaymentStatus.CANCELLED),
    ],
)
@pytest.mark.asyncio
async def test_recovery_uses_only_get_and_persists_provider_uid(
    operation_type: PaymentProviderOperationType,
    expected_status: PaymentStatus,
) -> None:
    context, operation = await make_unknown_reconciliation_operation(operation_type)
    operation_uid = str(uuid4())
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        assert "RequestID" not in request.headers
        return httpx.Response(
            200,
            json={
                "transactions": [
                    {
                        "uid": operation_uid,
                        "type": operation_type.value.lower(),
                        "status": "successful",
                        "parent_uid": operation.parent_provider_transaction_id,
                        "amount": operation.amount_minor,
                        "currency": operation.currency,
                        "tracking_id": operation.provider_tracking_id,
                        "test": True,
                        "shop_id": context.domain.account.external_merchant_id,
                        "credit_card": {"number": "must-not-be-stored"},
                    }
                ]
            },
        )

    async with PaymentHttpClient(
        settings=context.settings,
        transport=httpx.MockTransport(handler),
    ) as http_client:
        async with SessionFactory() as db:
            assert await PaymentReconciliationProcessor(
                db,
                credential_resolver=context.resolver,
                settings=context.settings,
                http_client=http_client,
                operation_id=operation.id,
            ).process_next()
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == expected_status
        assert stored is not None and stored.provider_operation_id == operation_uid
        assert "must-not-be-stored" not in repr(stored)
    assert methods == ["GET"]


@pytest.mark.parametrize(
    ("scenario", "operation_type", "expected_payment", "expected_session", "starts"),
    [
        (
            "success",
            PaymentProviderOperationType.CAPTURE,
            PaymentStatus.PAID,
            WashSessionStatus.STARTED,
            1,
        ),
        (
            "station_busy",
            PaymentProviderOperationType.VOID,
            PaymentStatus.CANCELLED,
            WashSessionStatus.START_FAILED,
            0,
        ),
    ],
)
@pytest.mark.asyncio
async def test_equipment_to_reconciliation_recovery_end_to_end(
    scenario: str,
    operation_type: PaymentProviderOperationType,
    expected_payment: PaymentStatus,
    expected_session: WashSessionStatus,
    starts: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = await make_bepaid_webhook_context()
    response = await post_bepaid_webhook(context, bepaid_webhook_body(context))
    assert response.status_code == 200
    equipment = FakeEquipmentProvider(scenario)  # type: ignore[arg-type]
    async with SessionFactory() as db:
        command = await db.scalar(
            select(EquipmentCommand)
            .join(WashSession)
            .where(WashSession.payment_id == context.payment_id)
        )
        assert command is not None
        command_id = command.id
        await db.rollback()
        assert await process_next_command(
            db,
            equipment_provider=equipment,
            command_id=command_id,
        )
        operation = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.payment_id == context.payment_id
            )
        )
        assert operation is not None and operation.operation_type == operation_type
        now = datetime.now(UTC)
        operation.status = PaymentProviderOperationStatus.UNKNOWN
        operation.attempt_count = 1
        operation.available_at = None
        operation.unknown_since = now
        operation.reconciliation_status = PaymentReconciliationStatus.PENDING
        operation.next_reconciliation_at = now
        await db.commit()

    candidate = reconciliation_candidate(context, operation)
    provider = ReconciliationProvider((candidate,))
    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)

    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        session = await db.scalar(
            select(WashSession).where(WashSession.payment_id == context.payment_id)
        )
        operations = list(
            (
                await db.scalars(
                    select(PaymentProviderOperation).where(
                        PaymentProviderOperation.payment_id == context.payment_id
                    )
                )
            ).all()
        )
        commands = list(
            (
                await db.scalars(
                    select(EquipmentCommand)
                    .join(WashSession)
                    .where(WashSession.payment_id == context.payment_id)
                )
            ).all()
        )
        assert payment is not None and payment.status == expected_payment
        assert session is not None and session.status == expected_session
        assert len(operations) == 1
        assert operations[0].status == PaymentProviderOperationStatus.SUCCEEDED
        assert len(commands) == 1
        assert len(equipment.executed_keys) == starts


async def make_paid_capture_context() -> tuple[BePaidWebhookContext, PaymentProviderOperation]:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, PaymentProviderOperationType.CAPTURE)
    async with PaymentHttpClient(
        settings=context.settings,
        transport=httpx.MockTransport(
            successful_operation_handler(PaymentProviderOperationType.CAPTURE)
        ),
    ) as http_client:
        async with SessionFactory() as db:
            operation = await execute_bepaid_operation(
                db,
                context,
                PaymentProviderOperationType.CAPTURE,
                http_client,
            )
    return context, operation


async def make_refund_actor(role: UserRole = UserRole.PLATFORM_ADMIN) -> User:
    async with SessionFactory() as db:
        actor = User(phone=f"+37525{uuid4().int % 10_000_000:07d}", role=role)
        db.add(actor)
        await db.commit()
        await db.refresh(actor)
        return actor


def refund_payload(
    *,
    reason_code: RefundReasonCode = RefundReasonCode.CUSTOMER_REQUEST,
    reason_text: str | None = "Customer requested a full refund",
) -> RefundCreate:
    return RefundCreate(reason_code=reason_code, reason_text=reason_text)


@pytest.mark.parametrize("role", [UserRole.CLIENT, UserRole.OWNER, UserRole.MANAGER])
@pytest.mark.asyncio
async def test_non_platform_roles_cannot_create_refund(role: UserRole) -> None:
    context, _ = await make_paid_capture_context()
    actor = await make_refund_actor(role)

    async def current_user_override() -> User:
        return actor

    app.dependency_overrides[get_current_user] = current_user_override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                f"/api/v1/admin/payments/{context.payment_id}/refunds",
                headers={"Idempotency-Key": f"refund-{uuid4()}"},
                json={"reason_code": "CUSTOMER_REQUEST"},
            )
        assert response.status_code == 403
        async with SessionFactory() as db:
            count = await db.scalar(
                select(func.count(Refund.id)).where(Refund.payment_id == context.payment_id)
            )
            payment = await db.get(PaymentTransaction, context.payment_id)
            assert count == 0
            assert payment is not None and payment.status == PaymentStatus.PAID
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("role", [UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN])
@pytest.mark.asyncio
async def test_platform_administrators_can_create_full_refund(role: UserRole) -> None:
    context, capture = await make_paid_capture_context()
    actor = await make_refund_actor(role)

    async def current_user_override() -> User:
        return actor

    app.dependency_overrides[get_current_user] = current_user_override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                f"/api/v1/admin/payments/{context.payment_id}/refunds",
                headers={"Idempotency-Key": f"refund-{uuid4()}"},
                json={
                    "reason_code": "CUSTOMER_REQUEST",
                    "reason_text": "  Customer   requested refund  ",
                },
            )
        assert response.status_code == 201
        body = response.json()
        assert body["amount_minor"] == capture.amount_minor
        assert body["currency"] == capture.currency
        assert body["status"] == RefundStatus.APPROVED.value
        assert body["reason_text"] == "Customer requested refund"
        assert not {
            "capture_operation_id",
            "provider_account_id",
            "provider_refund_id",
            "idempotency_key",
            "request_hash",
            "parent_uid",
            "capture_uid",
            "merchant_id",
            "credential_reference",
        }.intersection(body)
        async with SessionFactory() as db:
            payment = await db.get(PaymentTransaction, context.payment_id)
            assert payment is not None and payment.status == PaymentStatus.REFUND_PENDING
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_refund_api_rejects_all_server_owned_financial_fields() -> None:
    context, _ = await make_paid_capture_context()
    actor = await make_refund_actor()

    async def current_user_override() -> User:
        return actor

    app.dependency_overrides[get_current_user] = current_user_override
    forbidden_fields: dict[str, object] = {
        "amount_minor": 1,
        "currency": "USD",
        "provider": "other",
        "provider_account_id": str(uuid4()),
        "parent_uid": "attacker-parent",
        "capture_uid": "attacker-capture",
        "request_id": str(uuid4()),
    }
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for field, value in forbidden_fields.items():
                response = await client.post(
                    f"/api/v1/admin/payments/{context.payment_id}/refunds",
                    headers={"Idempotency-Key": f"refund-{uuid4()}"},
                    json={"reason_code": "CUSTOMER_REQUEST", field: value},
                )
                assert response.status_code == 422, field
        async with SessionFactory() as db:
            count = await db.scalar(
                select(func.count(Refund.id)).where(Refund.payment_id == context.payment_id)
            )
            assert count == 0
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "payment_status",
    [
        PaymentStatus.CREATED,
        PaymentStatus.AUTHORIZED,
        PaymentStatus.EQUIPMENT_START_PENDING,
        PaymentStatus.CAPTURE_PENDING,
        PaymentStatus.CANCELLED,
        PaymentStatus.REFUNDED,
        PaymentStatus.MANUAL_REVIEW,
    ],
)
@pytest.mark.asyncio
async def test_only_paid_payment_is_refund_eligible(payment_status: PaymentStatus) -> None:
    context, _ = await make_paid_capture_context()
    actor = await make_refund_actor()
    async with SessionFactory() as db:
        async with db.begin():
            payment = await db.get(PaymentTransaction, context.payment_id)
            assert payment is not None
            payment.status = payment_status
        with pytest.raises(ConflictError, match="financially settled"):
            await create_full_refund(
                db,
                payment_id=context.payment_id,
                actor=actor,
                payload=refund_payload(),
                idempotency_key=f"refund-{uuid4()}",
            )
        assert (
            await db.scalar(
                select(func.count(Refund.id)).where(Refund.payment_id == context.payment_id)
            )
            == 0
        )


@pytest.mark.parametrize("corruption", ["capture_status", "capture_uid", "merchant", "amount"])
@pytest.mark.asyncio
async def test_invalid_capture_or_merchant_binding_blocks_refund(corruption: str) -> None:
    context, capture = await make_paid_capture_context()
    actor = await make_refund_actor()
    async with SessionFactory() as db:
        async with db.begin():
            if corruption == "merchant":
                payment = await db.get(PaymentTransaction, context.payment_id)
                assert payment is not None
                payment.provider_merchant_id = "corrupt-merchant"
            elif corruption == "capture_status":
                stored = await db.get(PaymentProviderOperation, capture.id)
                assert stored is not None
                stored.status = PaymentProviderOperationStatus.FAILED
            elif corruption == "amount":
                await db.execute(
                    PaymentProviderOperation.__table__.update()
                    .where(PaymentProviderOperation.id == capture.id)
                    .values(amount_minor=capture.amount_minor + 1)
                )
            else:
                await db.execute(
                    PaymentProviderOperation.__table__.update()
                    .where(PaymentProviderOperation.id == capture.id)
                    .values(provider_operation_id=None)
                )
        with pytest.raises(ConflictError, match="binding|required"):
            await create_full_refund(
                db,
                payment_id=context.payment_id,
                actor=actor,
                payload=refund_payload(),
                idempotency_key=f"refund-{uuid4()}",
            )


@pytest.mark.asyncio
async def test_full_refund_uses_capture_minor_units_and_immutable_bindings() -> None:
    context, capture = await make_paid_capture_context()
    actor = await make_refund_actor()
    async with SessionFactory() as db:
        refund = await create_full_refund(
            db,
            payment_id=context.payment_id,
            actor=actor,
            payload=refund_payload(reason_code=RefundReasonCode.SERVICE_QUALITY),
            idempotency_key=f"refund-{uuid4()}",
        )
        assert isinstance(refund.amount_minor, int)
        assert refund.amount_minor == capture.amount_minor
        assert refund.currency == capture.currency
        assert refund.capture_operation_id == capture.id
        assert refund.provider_account_id == context.domain.account.id
        assert refund.requested_by_user_id == actor.id
        assert refund.provider_refund_id is None
        assert refund.status == RefundStatus.APPROVED


def test_refundable_amount_never_becomes_negative() -> None:
    assert refundable_amount(captured_amount_minor=1000, committed_refund_minor=0) == 1000
    assert refundable_amount(captured_amount_minor=1000, committed_refund_minor=1000) == 0
    with pytest.raises(ConflictError, match="ledger exceeds"):
        refundable_amount(captured_amount_minor=1000, committed_refund_minor=1001)


@pytest.mark.asyncio
async def test_refund_idempotency_replays_same_request_and_rejects_changed_payload() -> None:
    context, _ = await make_paid_capture_context()
    actor = await make_refund_actor()
    key = f"refund-{uuid4()}"
    payload = refund_payload()
    ids: list[UUID] = []
    for _ in range(10):
        async with SessionFactory() as db:
            refund = await create_full_refund(
                db,
                payment_id=context.payment_id,
                actor=actor,
                payload=payload,
                idempotency_key=key,
            )
            ids.append(refund.id)
    assert len(set(ids)) == 1
    async with SessionFactory() as db:
        with pytest.raises(ConflictError, match="another refund payload"):
            await create_full_refund(
                db,
                payment_id=context.payment_id,
                actor=actor,
                payload=refund_payload(reason_code=RefundReasonCode.DUPLICATE_CHARGE),
                idempotency_key=key,
            )
        assert (
            await db.scalar(
                select(func.count(Refund.id)).where(Refund.payment_id == context.payment_id)
            )
            == 1
        )


@pytest.mark.asyncio
async def test_two_concurrent_admins_create_at_most_one_refund() -> None:
    context, capture = await make_paid_capture_context()
    first_actor = await make_refund_actor()
    second_actor = await make_refund_actor(UserRole.SUPER_ADMIN)

    async def request(actor: User):
        async with SessionFactory() as db:
            try:
                return await create_full_refund(
                    db,
                    payment_id=context.payment_id,
                    actor=actor,
                    payload=refund_payload(),
                    idempotency_key=f"refund-{uuid4()}",
                )
            except ConflictError as exc:
                return exc

    results = await asyncio.gather(request(first_actor), request(second_actor))
    assert sum(isinstance(result, Refund) for result in results) == 1
    assert sum(isinstance(result, ConflictError) for result in results) == 1
    async with SessionFactory() as db:
        refunds = list(
            (await db.scalars(select(Refund).where(Refund.payment_id == context.payment_id))).all()
        )
        assert len(refunds) == 1
        assert refunds[0].amount_minor == capture.amount_minor
        assert refunds[0].amount_minor <= capture.amount_minor


@pytest.mark.asyncio
async def test_pre_provider_refund_can_be_cancelled_and_payment_returns_to_paid() -> None:
    context, _ = await make_paid_capture_context()
    actor = await make_refund_actor()
    async with SessionFactory() as db:
        refund = await create_full_refund(
            db,
            payment_id=context.payment_id,
            actor=actor,
            payload=refund_payload(),
            idempotency_key=f"refund-{uuid4()}",
        )
        cancelled = await cancel_refund(db, refund_id=refund.id, actor=actor)
        payment = await db.get(PaymentTransaction, context.payment_id)
        restore_audit = await db.scalar(
            select(AuditLog).where(
                AuditLog.entity_id == context.payment_id,
                AuditLog.event_type == "payment_refund_payment_restored",
            )
        )
        assert cancelled.status == RefundStatus.CANCELLED
        assert cancelled.cancelled_at is not None
        assert payment is not None and payment.status == PaymentStatus.PAID
        assert restore_audit is not None and restore_audit.actor_user_id == actor.id


@pytest.mark.parametrize(
    "noncancellable_status",
    [
        RefundStatus.PROVIDER_PENDING,
        RefundStatus.SUCCEEDED,
        RefundStatus.UNKNOWN,
        RefundStatus.MANUAL_REVIEW,
    ],
)
@pytest.mark.asyncio
async def test_refund_cannot_be_cancelled_after_provider_processing_starts(
    noncancellable_status: RefundStatus,
) -> None:
    context, _ = await make_paid_capture_context()
    actor = await make_refund_actor()
    async with SessionFactory() as db:
        refund = await create_full_refund(
            db,
            payment_id=context.payment_id,
            actor=actor,
            payload=refund_payload(),
            idempotency_key=f"refund-{uuid4()}",
        )
        async with db.begin():
            stored = await db.get(Refund, refund.id)
            assert stored is not None
            stored.status = noncancellable_status
        with pytest.raises(ConflictError, match="pre-provider"):
            await cancel_refund(db, refund_id=refund.id, actor=actor)
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None and payment.status == PaymentStatus.REFUND_PENDING


@pytest.mark.asyncio
async def test_refund_audit_is_attributed_and_excludes_unsafe_data(capsys) -> None:
    context, _ = await make_paid_capture_context()
    actor = await make_refund_actor()
    unsafe_reason = "SECRET-CREDENTIAL raw-provider-payload"
    async with SessionFactory() as db:
        refund = await create_full_refund(
            db,
            payment_id=context.payment_id,
            actor=actor,
            payload=refund_payload(reason_text=unsafe_reason),
            idempotency_key=f"refund-{uuid4()}",
        )
        events = list(
            (
                await db.scalars(
                    select(AuditLog).where(
                        AuditLog.entity_id == refund.id,
                        AuditLog.event_type.in_(
                            ["payment_refund_requested", "payment_refund_approved"]
                        ),
                    )
                )
            ).all()
        )
        assert len(events) == 2
        assert all(event.actor_user_id == actor.id for event in events)
        serialized = json.dumps([event.data for event in events], sort_keys=True)
        assert unsafe_reason not in serialized
        assert "credential" not in serialized.lower()
        assert "provider" not in serialized.lower()
    assert unsafe_reason not in capsys.readouterr().out


@pytest.mark.parametrize(
    "unsafe_reason",
    ["card 4111 1111 1111 1111", "CVV: 123"],
)
def test_refund_reason_rejects_card_credentials(unsafe_reason: str) -> None:
    with pytest.raises(ValueError, match="card credentials"):
        refund_payload(reason_text=unsafe_reason)


@pytest.mark.asyncio
async def test_admin_can_list_read_and_cancel_sanitized_refund() -> None:
    context, capture = await make_paid_capture_context()
    actor = await make_refund_actor()

    async def current_user_override() -> User:
        return actor

    app.dependency_overrides[get_current_user] = current_user_override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                f"/api/v1/admin/payments/{context.payment_id}/refunds",
                headers={"Idempotency-Key": f"refund-{uuid4()}"},
                json={"reason_code": "OPERATOR_CORRECTION"},
            )
            assert created.status_code == 201
            refund_id = created.json()["id"]
            listed = await client.get(f"/api/v1/admin/payments/{context.payment_id}/refunds")
            read = await client.get(f"/api/v1/admin/refunds/{refund_id}")
            cancelled = await client.post(f"/api/v1/admin/refunds/{refund_id}/cancel")
        assert listed.status_code == 200 and len(listed.json()) == 1
        assert read.status_code == 200 and read.json()["id"] == refund_id
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == RefundStatus.CANCELLED.value
        for body in (created.json(), listed.json()[0], read.json(), cancelled.json()):
            assert body["amount_minor"] == capture.amount_minor
            assert "capture_operation_id" not in body
            assert "provider_account_id" not in body
            assert "provider_refund_id" not in body
            assert "credential_reference" not in body
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_paid_capture_to_approved_refund_has_no_refund_provider_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, capture = await make_paid_capture_context()
    actor = await make_refund_actor()
    refund_calls = 0

    async def forbidden_refund(*args, **kwargs):
        nonlocal refund_calls
        refund_calls += 1
        raise AssertionError("Task 7A must not call a provider refund")

    monkeypatch.setattr(FakePaymentProvider, "refund", forbidden_refund)
    async with SessionFactory() as db:
        refund = await create_full_refund(
            db,
            payment_id=context.payment_id,
            actor=actor,
            payload=refund_payload(reason_code=RefundReasonCode.CUSTOMER_REQUEST),
            idempotency_key=f"refund-{uuid4()}",
        )
        payment = await db.get(PaymentTransaction, context.payment_id)
        capture_count = await db.scalar(
            select(func.count(PaymentProviderOperation.id)).where(
                PaymentProviderOperation.payment_id == context.payment_id,
                PaymentProviderOperation.operation_type == PaymentProviderOperationType.CAPTURE,
                PaymentProviderOperation.status == PaymentProviderOperationStatus.SUCCEEDED,
            )
        )
        refund_count = await db.scalar(
            select(func.count(Refund.id)).where(Refund.payment_id == context.payment_id)
        )
        assert payment is not None and payment.status == PaymentStatus.REFUND_PENDING
        assert payment.status != PaymentStatus.REFUNDED
        assert capture_count == 1
        assert refund_count == 1
        assert refund.capture_operation_id == capture.id
        assert refund.status == RefundStatus.APPROVED
        assert refund.provider_refund_id is None
    assert refund_calls == 0


@pytest.mark.asyncio
async def test_unknown_equipment_state_cannot_create_refund() -> None:
    domain = await make_domain()
    _, detached_payment = await reserve_and_pay(domain)
    actor = await make_refund_actor()
    equipment = FakeEquipmentProvider("acknowledgement_lost")
    async with SessionFactory() as db:
        await authorize(db, detached_payment)
        command = await db.scalar(
            select(EquipmentCommand)
            .join(WashSession)
            .where(WashSession.payment_id == detached_payment.id)
        )
        assert command is not None
        command_id = command.id
        await db.rollback()
        assert await process_next_command(
            db,
            equipment_provider=equipment,
            command_id=command_id,
        )
        payment = await db.get(PaymentTransaction, detached_payment.id)
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert payment.failure_code == "equipment_execution_unknown"
        await db.rollback()
        with pytest.raises(ConflictError, match="financially settled"):
            await create_full_refund(
                db,
                payment_id=detached_payment.id,
                actor=actor,
                payload=refund_payload(reason_code=RefundReasonCode.SERVICE_NOT_DELIVERED),
                idempotency_key=f"refund-{uuid4()}",
            )
        assert (
            await db.scalar(
                select(func.count(Refund.id)).where(Refund.payment_id == detached_payment.id)
            )
            == 0
        )


@pytest.mark.asyncio
async def test_refund_financial_binding_is_immutable() -> None:
    context, _ = await make_paid_capture_context()
    actor = await make_refund_actor()
    async with SessionFactory() as db:
        refund = await create_full_refund(
            db,
            payment_id=context.payment_id,
            actor=actor,
            payload=refund_payload(),
            idempotency_key=f"refund-{uuid4()}",
        )
    async with SessionFactory() as db:
        stored = await db.get(Refund, refund.id)
        assert stored is not None
        stored.amount_minor += 1
        with pytest.raises(ValueError, match="immutable"):
            await db.flush()
        await db.rollback()


@pytest.mark.asyncio
async def test_cancellation_cannot_reverse_unrelated_manual_review() -> None:
    context, _ = await make_paid_capture_context()
    actor = await make_refund_actor()
    async with SessionFactory() as db:
        refund = await create_full_refund(
            db,
            payment_id=context.payment_id,
            actor=actor,
            payload=refund_payload(),
            idempotency_key=f"refund-{uuid4()}",
        )
    async with SessionFactory() as db:
        async with db.begin():
            payment = await db.get(PaymentTransaction, context.payment_id)
            assert payment is not None
            payment.status = PaymentStatus.MANUAL_REVIEW
            payment.failure_code = "webhook_amount_mismatch"
        with pytest.raises(ConflictError, match="not awaiting refund"):
            await cancel_refund(db, refund_id=refund.id, actor=actor)
        stored = await db.get(Refund, refund.id)
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert stored is not None and stored.status == RefundStatus.APPROVED
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert payment.failure_code == "webhook_amount_mismatch"


def test_no_customer_refund_execution_route_exists() -> None:
    routes = {
        (getattr(route, "path", ""), frozenset(getattr(route, "methods", set())))
        for route in app.routes
    }
    assert not any(
        path.startswith("/api/v1/payments/") and path.endswith("/refunds") and "POST" in methods
        for path, methods in routes
    )


async def make_refund_operation_context(
    *,
    reason_code: RefundReasonCode = RefundReasonCode.CUSTOMER_REQUEST,
) -> tuple[
    BePaidWebhookContext,
    PaymentProviderOperation,
    Refund,
    PaymentProviderOperation,
    User,
]:
    context, capture = await make_paid_capture_context()
    actor = await make_refund_actor()
    async with SessionFactory() as db:
        refund = await create_full_refund(
            db,
            payment_id=context.payment_id,
            actor=actor,
            payload=refund_payload(reason_code=reason_code),
            idempotency_key=f"refund-{uuid4()}",
        )
        operation = await db.scalar(
            select(PaymentProviderOperation).where(PaymentProviderOperation.refund_id == refund.id)
        )
        assert operation is not None
        return context, capture, refund, operation, actor


def refund_success_response(
    operation: PaymentProviderOperation,
    *,
    uid: str | None = None,
    status: str = "successful",
    **overrides: object,
) -> dict[str, object]:
    transaction: dict[str, object] = {
        "uid": uid or str(uuid4()),
        "type": "refund",
        "status": status,
        "parent_uid": operation.parent_provider_transaction_id,
        "amount": operation.amount_minor,
        "currency": operation.currency,
        "tracking_id": operation.provider_tracking_id,
        "test": True,
        "shop_id": None,
        "code": "S.0000" if status == "successful" else "F.0105",
    }
    transaction.update(overrides)
    return {"transaction": transaction}


@pytest.mark.parametrize(
    ("reason_code", "expected"),
    [
        (RefundReasonCode.CUSTOMER_REQUEST, "Customer request"),
        (RefundReasonCode.SERVICE_NOT_DELIVERED, "Service not delivered"),
        (RefundReasonCode.SERVICE_QUALITY, "Service quality issue"),
        (RefundReasonCode.DUPLICATE_CHARGE, "Duplicate charge"),
        (RefundReasonCode.OPERATOR_CORRECTION, "Operator correction"),
        (RefundReasonCode.OTHER, "Administrative refund"),
    ],
)
def test_refund_provider_reason_is_controlled(reason_code: RefundReasonCode, expected: str) -> None:
    assert refund_provider_reason(reason_code) == expected


@pytest.mark.asyncio
async def test_approved_refund_enqueues_one_immutable_provider_operation() -> None:
    context, capture, refund, operation, _ = await make_refund_operation_context()
    assert operation.operation_type == PaymentProviderOperationType.REFUND
    assert operation.refund_id == refund.id
    assert operation.payment_id == context.payment_id
    assert operation.provider_account_id == context.domain.account.id
    assert operation.parent_provider_transaction_id == capture.provider_operation_id
    assert operation.amount_minor == refund.amount_minor
    assert operation.currency == refund.currency
    assert operation.provider_tracking_id == str(operation.id)
    assert operation.request_id == provider_operation_request_id(
        context.payment_id,
        PaymentProviderOperationType.REFUND,
        refund_id=refund.id,
    )
    assert operation.request_id != capture.request_id
    async with SessionFactory() as db:
        count = await db.scalar(
            select(func.count(PaymentProviderOperation.id)).where(
                PaymentProviderOperation.refund_id == refund.id
            )
        )
        assert count == 1


@pytest.mark.asyncio
async def test_refund_worker_success_uses_capture_uid_and_finalizes_refunded() -> None:
    context, capture, refund, operation, _ = await make_refund_operation_context(
        reason_code=RefundReasonCode.SERVICE_QUALITY
    )
    requests: list[httpx.Request] = []
    refund_uid = str(uuid4())

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=refund_success_response(operation, uid=refund_uid))

    async with PaymentHttpClient(
        settings=context.settings, transport=httpx.MockTransport(handler)
    ) as http_client:
        async with SessionFactory() as db:
            assert await PaymentSettlementProcessor(
                db,
                credential_resolver=context.resolver,
                settings=context.settings,
                http_client=http_client,
                operation_id=operation.id,
            ).process_next()

    assert len(requests) == 1
    body = json.loads(requests[0].content)["request"]
    assert body == {
        "parent_uid": capture.provider_operation_id,
        "amount": refund.amount_minor,
        "reason": "Service quality issue",
    }
    assert requests[0].headers["RequestID"] == operation.request_id
    async with SessionFactory() as db:
        stored_payment = await db.get(PaymentTransaction, context.payment_id)
        stored_refund = await db.get(Refund, refund.id)
        stored_operation = await db.get(PaymentProviderOperation, operation.id)
        audit_events = list(
            (await db.scalars(select(AuditLog).where(AuditLog.entity_id == operation.id))).all()
        )
        assert stored_payment is not None and stored_payment.status == PaymentStatus.REFUNDED
        assert stored_refund is not None and stored_refund.status == RefundStatus.SUCCEEDED
        assert stored_refund.provider_refund_id == refund_uid
        assert stored_operation is not None
        assert stored_operation.status == PaymentProviderOperationStatus.SUCCEEDED
        assert stored_operation.provider_operation_id == refund_uid
        assert stored_operation.provider_operation_id != capture.provider_operation_id
        assert {
            "payment_refund_provider_enqueued",
            "payment_refund_provider_requested",
            "payment_refund_provider_succeeded",
        }.issubset({event.event_type for event in audit_events})
        audit_json = json.dumps([event.data for event in audit_events], sort_keys=True)
        assert "credential_reference" not in audit_json
        assert "Authorization" not in audit_json
        assert "Service quality issue" not in audit_json


@pytest.mark.parametrize("outcome", ["rejected", "unknown"])
@pytest.mark.asyncio
async def test_refund_worker_never_claims_money_returned_without_positive_evidence(
    outcome: str,
) -> None:
    context, _, refund, operation, _ = await make_refund_operation_context()
    if outcome == "rejected":
        response = httpx.Response(200, json=refund_success_response(operation, status="failed"))
    else:
        response = httpx.Response(
            200,
            json=refund_success_response(operation, currency="USD"),
        )
    async with PaymentHttpClient(
        settings=context.settings,
        transport=httpx.MockTransport(lambda _: response),
    ) as http_client:
        async with SessionFactory() as db:
            await PaymentSettlementProcessor(
                db,
                credential_resolver=context.resolver,
                settings=context.settings,
                http_client=http_client,
                operation_id=operation.id,
            ).process_next()
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored_refund = await db.get(Refund, refund.id)
        stored_operation = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status != PaymentStatus.REFUNDED
        assert stored_refund is not None
        assert stored_operation is not None
        if outcome == "rejected":
            assert payment.status == PaymentStatus.MANUAL_REVIEW
            assert stored_refund.status == RefundStatus.FAILED
            assert stored_operation.status == PaymentProviderOperationStatus.FAILED
        else:
            assert payment.status == PaymentStatus.REFUND_PENDING
            assert stored_refund.status == RefundStatus.UNKNOWN
            assert stored_operation.status == PaymentProviderOperationStatus.UNKNOWN


@pytest.mark.asyncio
async def test_refund_keeps_original_account_when_company_default_changes() -> None:
    context, _, refund, operation, _ = await make_refund_operation_context()
    original_account_id = operation.provider_account_id
    async with SessionFactory() as db:
        async with db.begin():
            original = await db.get(PaymentProviderAccount, original_account_id)
            assert original is not None
            original.is_default = False
            replacement = PaymentProviderAccount(
                company_id=original.company_id,
                provider="bepaid",
                provider_mode=PaymentProviderAccountMode.SANDBOX,
                external_merchant_id=f"replacement-{uuid4()}",
                credential_reference="bepaid/sandbox/replacement",
                status=PaymentProviderAccountStatus.ACTIVE,
                is_default=True,
                activated_at=datetime.now(UTC),
            )
            db.add(replacement)
    async with SessionFactory() as db:
        stored = await db.get(PaymentProviderOperation, operation.id)
        stored_refund = await db.get(Refund, refund.id)
        assert stored is not None and stored.provider_account_id == original_account_id
        assert (
            stored_refund is not None and stored_refund.provider_account_id == original_account_id
        )


@pytest.mark.asyncio
async def test_missing_capture_uid_or_over_refund_blocks_provider_submission() -> None:
    context, capture, refund, operation, _ = await make_refund_operation_context()
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=refund_success_response(operation))

    async with SessionFactory() as db:
        async with db.begin():
            await db.execute(
                PaymentProviderOperation.__table__.update()
                .where(PaymentProviderOperation.id == capture.id)
                .values(provider_operation_id=None)
            )
            await db.execute(
                Refund.__table__.update()
                .where(Refund.id == refund.id)
                .values(amount_minor=capture.amount_minor + 1)
            )
    async with PaymentHttpClient(
        settings=context.settings, transport=httpx.MockTransport(handler)
    ) as http_client:
        async with SessionFactory() as db:
            assert not await PaymentSettlementProcessor(
                db,
                credential_resolver=context.resolver,
                settings=context.settings,
                http_client=http_client,
                operation_id=operation.id,
            ).process_next()
    assert calls == 0
    async with SessionFactory() as db:
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert stored is not None and stored.status == PaymentProviderOperationStatus.UNKNOWN
        assert stored.reconciliation_status == PaymentReconciliationStatus.PENDING


@pytest.mark.asyncio
async def test_pending_refund_can_cancel_but_claimed_refund_cannot() -> None:
    context, _, refund, operation, actor = await make_refund_operation_context()
    async with SessionFactory() as db:
        cancelled = await cancel_refund(db, refund_id=refund.id, actor=actor)
        stored_operation = await db.get(PaymentProviderOperation, operation.id)
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert cancelled.status == RefundStatus.CANCELLED
        assert stored_operation is not None
        assert stored_operation.status == PaymentProviderOperationStatus.CANCELLED
        assert payment is not None and payment.status == PaymentStatus.PAID

    context, _, refund, operation, actor = await make_refund_operation_context()
    first_db = SessionFactory()
    try:
        claim = await PaymentSettlementProcessor(
            first_db,
            credential_resolver=context.resolver,
            settings=context.settings,
            operation_id=operation.id,
        ).claim_next()
        assert claim is not None
        async with SessionFactory() as second_db:
            with pytest.raises(ConflictError, match="already started|pre-provider"):
                await cancel_refund(second_db, refund_id=refund.id, actor=actor)
    finally:
        await first_db.close()


@pytest.mark.asyncio
async def test_ten_refund_replays_and_two_workers_keep_one_financial_operation() -> None:
    context, _ = await make_paid_capture_context()
    actor = await make_refund_actor()
    key = f"refund-replay-{uuid4()}"
    refund_ids: list[UUID] = []
    for _ in range(10):
        async with SessionFactory() as db:
            replay = await create_full_refund(
                db,
                payment_id=context.payment_id,
                actor=actor,
                payload=refund_payload(),
                idempotency_key=key,
            )
            refund_ids.append(replay.id)
    assert len(set(refund_ids)) == 1
    async with SessionFactory() as db:
        operation = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.refund_id == refund_ids[0]
            )
        )
        assert operation is not None
        count = await db.scalar(
            select(func.count(PaymentProviderOperation.id)).where(
                PaymentProviderOperation.refund_id == refund_ids[0]
            )
        )
        assert count == 1

    first_db = SessionFactory()
    second_db = SessionFactory()
    try:
        first, second = await asyncio.gather(
            PaymentSettlementProcessor(
                first_db,
                credential_resolver=context.resolver,
                settings=context.settings,
                operation_id=operation.id,
            ).claim_next(),
            PaymentSettlementProcessor(
                second_db,
                credential_resolver=context.resolver,
                settings=context.settings,
                operation_id=operation.id,
            ).claim_next(),
        )
        assert sum(claim is not None for claim in (first, second)) == 1
    finally:
        await first_db.close()
        await second_db.close()


async def make_unknown_refund_operation(
    *,
    provider_operation_id: str | None = None,
) -> tuple[BePaidWebhookContext, Refund, PaymentProviderOperation]:
    context, _, refund, operation, _ = await make_refund_operation_context()
    async with SessionFactory() as db:
        async with db.begin():
            stored_refund = await db.get(Refund, refund.id)
            stored = await db.get(PaymentProviderOperation, operation.id)
            assert stored_refund is not None and stored is not None
            now = datetime.now(UTC)
            stored_refund.status = RefundStatus.UNKNOWN
            stored.status = PaymentProviderOperationStatus.UNKNOWN
            stored.available_at = None
            stored.unknown_since = now
            stored.provider_operation_id = provider_operation_id
            stored.reconciliation_status = PaymentReconciliationStatus.PENDING
            stored.next_reconciliation_at = now
        return context, stored_refund, stored


@pytest.mark.parametrize("lookup", ["uid", "tracking"])
@pytest.mark.asyncio
async def test_refund_reconciliation_success_by_uid_or_tracking(
    lookup: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    known_uid = str(uuid4()) if lookup == "uid" else None
    context, refund, operation = await make_unknown_refund_operation(
        provider_operation_id=known_uid
    )
    candidate = reconciliation_candidate(context, operation, uid=known_uid)
    provider = ReconciliationProvider((candidate,))
    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored_refund = await db.get(Refund, refund.id)
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert payment is not None and payment.status == PaymentStatus.REFUNDED
        assert stored_refund is not None and stored_refund.status == RefundStatus.SUCCEEDED
        assert stored_refund.provider_refund_id == candidate.provider_operation_id
        assert stored is not None and stored.status == PaymentProviderOperationStatus.SUCCEEDED
    assert provider.uid_queries == ([known_uid] if known_uid is not None else [])
    assert provider.tracking_queries == (
        [operation.provider_tracking_id] if known_uid is None else []
    )


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("parent_uid", "wrong-capture"),
        ("amount_minor", 1001),
        ("currency", "USD"),
        ("merchant_id", "wrong-shop"),
    ],
)
@pytest.mark.asyncio
async def test_refund_uid_reconciliation_rejects_identity_mismatch(
    field: str,
    bad_value: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid = str(uuid4())
    context, refund, operation = await make_unknown_refund_operation(provider_operation_id=uid)
    provider = ReconciliationProvider(
        (reconciliation_candidate(context, operation, uid=uid, **{field: bad_value}),)
    )
    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored_refund = await db.get(Refund, refund.id)
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert stored_refund is not None and stored_refund.status == RefundStatus.MANUAL_REVIEW


@pytest.mark.parametrize(
    ("candidates", "expected_refund_status", "expected_payment_status"),
    [
        ("zero", RefundStatus.UNKNOWN, PaymentStatus.REFUND_PENDING),
        ("two", RefundStatus.MANUAL_REVIEW, PaymentStatus.MANUAL_REVIEW),
        ("failed", RefundStatus.FAILED, PaymentStatus.MANUAL_REVIEW),
        ("incomplete", RefundStatus.UNKNOWN, PaymentStatus.REFUND_PENDING),
    ],
)
@pytest.mark.asyncio
async def test_refund_reconciliation_non_success_outcomes(
    candidates: str,
    expected_refund_status: RefundStatus,
    expected_payment_status: PaymentStatus,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context, refund, operation = await make_unknown_refund_operation()
    exact = reconciliation_candidate(context, operation)
    values: tuple[ProviderOperationTransaction, ...]
    if candidates == "zero":
        values = ()
    elif candidates == "two":
        values = (exact, reconciliation_candidate(context, operation))
    elif candidates == "failed":
        values = (
            reconciliation_candidate(context, operation, status=ProviderOperationState.FAILED),
        )
    else:
        values = (
            reconciliation_candidate(context, operation, status=ProviderOperationState.INCOMPLETE),
        )
    provider = ReconciliationProvider(values)
    await run_reconciliation_with_provider(monkeypatch, context, operation, provider)
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored_refund = await db.get(Refund, refund.id)
        assert payment is not None and payment.status == expected_payment_status
        assert stored_refund is not None and stored_refund.status == expected_refund_status


@pytest.mark.asyncio
async def test_refund_response_loss_recovers_by_get_without_second_post() -> None:
    context, capture, refund, operation, _ = await make_refund_operation_context()
    refund_uid = str(uuid4())
    methods: list[str] = []
    request_ids: list[str] = []

    def lost_response(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        request_ids.append(request.headers["RequestID"])
        raise httpx.ReadTimeout("response lost", request=request)

    no_http_retry = context.settings.model_copy(update={"payment_max_retries": 0})
    async with PaymentHttpClient(
        settings=no_http_retry, transport=httpx.MockTransport(lost_response)
    ) as http_client:
        async with SessionFactory() as db:
            await PaymentSettlementProcessor(
                db,
                credential_resolver=context.resolver,
                settings=no_http_retry,
                http_client=http_client,
                operation_id=operation.id,
            ).process_next()

    def provider_truth(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        return httpx.Response(
            200,
            json={
                "transactions": [refund_success_response(operation, uid=refund_uid)["transaction"]]
            },
        )

    async with PaymentHttpClient(
        settings=context.settings, transport=httpx.MockTransport(provider_truth)
    ) as http_client:
        async with SessionFactory() as db:
            await PaymentReconciliationProcessor(
                db,
                credential_resolver=context.resolver,
                settings=context.settings,
                http_client=http_client,
                operation_id=operation.id,
            ).process_next()

    assert methods == ["POST", "GET"]
    assert request_ids == [operation.request_id]
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        stored_refund = await db.get(Refund, refund.id)
        stored_operation = await db.get(PaymentProviderOperation, operation.id)
        captures = await db.scalar(
            select(func.count(PaymentProviderOperation.id)).where(
                PaymentProviderOperation.payment_id == context.payment_id,
                PaymentProviderOperation.operation_type == PaymentProviderOperationType.CAPTURE,
                PaymentProviderOperation.status == PaymentProviderOperationStatus.SUCCEEDED,
            )
        )
        assert captures == 1
        assert payment is not None and payment.status == PaymentStatus.REFUNDED
        assert stored_refund is not None and stored_refund.status == RefundStatus.SUCCEEDED
        assert stored_operation is not None
        assert stored_operation.provider_operation_id == refund_uid
        assert stored_operation.parent_provider_transaction_id == capture.provider_operation_id
