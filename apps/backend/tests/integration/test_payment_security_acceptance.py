import asyncio
import base64
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.database import SessionFactory
from app.core.dependencies import get_current_user
from app.core.errors import ConflictError, DomainError
from app.core.logging import redact_sensitive_data
from app.integrations.payment_provider.base import (
    AuthorizationResult,
    CaptureResult,
    ProviderOperationOutcome,
    RefundResult,
    VoidResult,
)
from app.integrations.payment_provider.fake import FakePaymentProvider
from app.main import app
from app.modules.audit.models import AuditLog
from app.modules.equipment.models import EquipmentCommand
from app.modules.payments.bepaid_webhook_service import (
    process_bepaid_webhook,
    read_bounded_webhook_body,
)
from app.modules.payments.models import (
    PaymentEvent,
    PaymentProviderOperation,
    PaymentProviderOperationStatus,
    PaymentProviderOperationType,
    PaymentReconciliationStatus,
    PaymentStatus,
    PaymentTransaction,
    Refund,
    RefundStatus,
)
from app.modules.payments.provider_operations import (
    PaymentSettlementProcessor,
    enqueue_provider_operation,
)
from app.modules.payments.reconciliation import PaymentReconciliationProcessor
from app.modules.payments.refund_service import cancel_refund
from app.modules.payments.schemas import PaymentCreate, RefundCreate
from app.modules.payments.service import create_payment
from app.modules.payments.webhook_router import get_bepaid_webhook_credential_resolver
from app.modules.reservations.models import ReservationStatus, StationReservation
from app.modules.reservations.service import create_reservation
from app.modules.users.models import User, UserRole
from app.modules.wash_sessions.models import WashSession
from tests.integration.test_payment_flow import (
    BePaidWebhookContext,
    bepaid_signature,
    bepaid_webhook_body,
    make_bepaid_webhook_context,
    make_paid_capture_context,
    make_refund_actor,
    make_refund_operation_context,
    make_unknown_reconciliation_operation,
    make_unknown_refund_operation,
    prepare_bepaid_operation,
    reconciliation_candidate,
)
from tests.payment_security_assertions import (
    assert_irreversible_state_has_provider_evidence,
    assert_money_conservation,
)

pytestmark = [pytest.mark.integration, pytest.mark.payment_security]


class CountingAuthorizationProvider(FakePaymentProvider):
    def __init__(self) -> None:
        super().__init__()
        self.authorization_calls = 0

    async def create_authorization(
        self,
        *,
        payment_id: str,
        amount_minor: int,
        currency: str,
        request_id: str,
        expires_at: datetime,
    ) -> AuthorizationResult:
        self.authorization_calls += 1
        return await super().create_authorization(
            payment_id=payment_id,
            amount_minor=amount_minor,
            currency=currency,
            request_id=request_id,
            expires_at=expires_at,
        )


class StreamingRequest:
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks
        self.consumed = 0

    async def stream(self):
        for chunk in self.chunks:
            self.consumed += 1
            yield chunk


@pytest.mark.parametrize(
    ("authorized", "captured", "refunded"),
    [(0, 0, 0), (1000, 0, 0), (1000, 1000, 0), (1000, 1000, 1000)],
)
def test_money_conservation_accepts_only_minor_unit_full_refund_states(
    authorized: int, captured: int, refunded: int
) -> None:
    assert_money_conservation(
        authorized_amount_minor=authorized,
        captured_amount_minor=captured,
        refunded_amount_minor=refunded,
    )


@pytest.mark.parametrize(
    ("authorized", "captured", "refunded"),
    [(-1, 0, 0), (1000, -1, 0), (1000, 1001, 0), (1000, 500, 501), (1000, 500, 250)],
)
def test_money_conservation_rejects_impossible_financial_facts(
    authorized: int, captured: int, refunded: int
) -> None:
    with pytest.raises(AssertionError):
        assert_money_conservation(
            authorized_amount_minor=authorized,
            captured_amount_minor=captured,
            refunded_amount_minor=refunded,
        )
    with pytest.raises(AssertionError, match="integer minor units"):
        assert_money_conservation(
            authorized_amount_minor=1000,
            captured_amount_minor=1000,
            refunded_amount_minor=0.0,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize(
    "field",
    [
        "provider",
        "provider_account_id",
        "merchant_id",
        "shop_id",
        "company_id",
        "currency",
        "provider_transaction_id",
        "capture_uid",
        "refund_uid",
        "RequestID",
        "transaction_type",
        "payment_status",
        "authorized",
        "paid",
        "callback_url",
        "notification_url",
    ],
)
def test_mobile_payment_schema_rejects_server_owned_financial_identity(field: str) -> None:
    payload: dict[str, object] = {
        "reservation_id": str(uuid4()),
        "amount_minor": 1000,
        "payment_method": "card",
        field: True,
    }
    with pytest.raises(ValidationError):
        PaymentCreate.model_validate(payload)


@pytest.mark.parametrize(
    "field",
    ["amount_minor", "capture_uid", "provider_account_id", "RequestID", "refund_uid"],
)
def test_refund_schema_rejects_caller_owned_financial_overrides(field: str) -> None:
    with pytest.raises(ValidationError):
        RefundCreate.model_validate({"reason_code": "OTHER", field: "attacker-value"})


def test_irreversible_payment_states_require_trusted_external_evidence() -> None:
    payment_id = uuid4()
    account_id = uuid4()

    def payment(status: PaymentStatus) -> PaymentTransaction:
        return PaymentTransaction(
            id=payment_id,
            user_id=uuid4(),
            company_id=uuid4(),
            car_wash_id=uuid4(),
            station_id=uuid4(),
            reservation_id=uuid4(),
            tariff_version_id=uuid4(),
            provider="bepaid",
            provider_account_id=account_id,
            provider_merchant_id="trusted-shop",
            amount_minor=1000,
            bonus_amount_minor=0,
            card_amount_minor=1000,
            currency="BYN",
            status=status,
            idempotency_key=f"security-{uuid4()}",
            request_hash="0" * 64,
            payment_method="card",
        )

    def operation(
        operation_type: PaymentProviderOperationType,
        uid: str | None,
        *,
        parent_uid: str = "authorization-uid",
    ) -> PaymentProviderOperation:
        operation_id = uuid4()
        return PaymentProviderOperation(
            id=operation_id,
            payment_id=payment_id,
            provider_account_id=account_id,
            operation_type=operation_type,
            request_id=str(uuid4()),
            parent_provider_transaction_id=parent_uid,
            provider_tracking_id=str(operation_id),
            amount_minor=1000,
            currency="BYN",
            status=PaymentProviderOperationStatus.SUCCEEDED,
            provider_operation_id=uid,
        )

    for status in (PaymentStatus.PAID, PaymentStatus.CANCELLED, PaymentStatus.REFUNDED):
        with pytest.raises(AssertionError):
            assert_irreversible_state_has_provider_evidence(payment(status), [])

    capture = operation(PaymentProviderOperationType.CAPTURE, "capture-uid")
    void = operation(PaymentProviderOperationType.VOID, "void-uid")
    refund = operation(
        PaymentProviderOperationType.REFUND,
        "refund-uid",
        parent_uid="capture-uid",
    )
    assert_irreversible_state_has_provider_evidence(payment(PaymentStatus.PAID), [capture])
    assert_irreversible_state_has_provider_evidence(payment(PaymentStatus.CANCELLED), [void])
    assert_irreversible_state_has_provider_evidence(
        payment(PaymentStatus.REFUNDED), [capture, refund]
    )


@pytest.mark.asyncio
async def test_idempotency_header_rejects_blank_confusable_and_noncanonical_values() -> None:
    actor = User(id=uuid4(), phone="+375290000000", role=UserRole.CLIENT)

    async def current_user() -> User:
        return actor

    app.dependency_overrides[get_current_user] = current_user
    invalid_keys = [
        "",
        "        ",
        "short",
        " leading-key",
        "trailing-key ",
        "x" * 129,
    ]
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for key in invalid_keys:
                response = await client.post(
                    "/api/v1/payments",
                    headers={"Idempotency-Key": key},
                    json={
                        "reservation_id": str(uuid4()),
                        "amount_minor": 1000,
                        "payment_method": "card",
                    },
                )
                assert response.status_code == 422
                assert response.json() == {
                    "error": {"code": "validation_error", "message": "Request validation failed"}
                }
            with pytest.raises(UnicodeEncodeError):
                await client.post(
                    "/api/v1/payments",
                    headers={"Idempotency-Key": "ключ-платежа"},
                    json={},
                )
    finally:
        app.dependency_overrides.clear()


@pytest.mark.payment_concurrency
@pytest.mark.asyncio
async def test_twenty_concurrent_identical_payment_requests_create_one_authorization() -> None:
    from tests.integration.test_payment_flow import make_domain

    domain = await make_domain(user_count=1)
    async with SessionFactory() as db:
        reservation = await create_reservation(
            db, station_id=domain.station.id, user_id=domain.users[0].id
        )
    payload = PaymentCreate(
        reservation_id=reservation.reservation_id,
        amount_minor=1000,
        payment_method="fake",
    )
    provider = CountingAuthorizationProvider()
    key = f"security-payment-{uuid4()}"

    async def submit() -> UUID:
        async with SessionFactory() as db:
            response = await create_payment(
                db,
                user=domain.users[0],
                payload=payload,
                idempotency_key=key,
                provider=provider,
            )
            return response.payment_id

    payment_ids = await asyncio.gather(*(submit() for _ in range(20)))
    assert len(set(payment_ids)) == 1
    assert provider.authorization_calls == 1
    async with SessionFactory() as db:
        assert (
            await db.scalar(
                select(func.count(PaymentTransaction.id)).where(
                    PaymentTransaction.reservation_id == reservation.reservation_id
                )
            )
            == 1
        )


@pytest.mark.payment_concurrency
@pytest.mark.asyncio
async def test_fifty_competing_reservations_leave_at_most_one_active() -> None:
    from tests.integration.test_payment_flow import make_domain

    domain = await make_domain(user_count=50)

    async def reserve(user: User) -> object:
        async with SessionFactory() as db:
            return await create_reservation(db, station_id=domain.station.id, user_id=user.id)

    results = await asyncio.gather(
        *(reserve(user) for user in domain.users), return_exceptions=True
    )
    successes = [result for result in results if not isinstance(result, BaseException)]
    assert len(successes) == 1
    assert all(
        isinstance(result, ConflictError) for result in results if isinstance(result, BaseException)
    )
    async with SessionFactory() as db:
        active = await db.scalar(
            select(func.count(StationReservation.id)).where(
                StationReservation.station_id == domain.station.id,
                StationReservation.status == ReservationStatus.ACTIVE,
            )
        )
        assert active == 1


@pytest.mark.payment_concurrency
@pytest.mark.asyncio
async def test_one_hundred_signed_webhook_replays_have_one_business_effect() -> None:
    context = await make_bepaid_webhook_context()
    raw_body = bepaid_webhook_body(context)
    signature = bepaid_signature(context.private_key, raw_body)
    authorization = base64.b64encode(
        f"{context.credentials.shop_id}:{context.credentials.secret_key.get_secret_value()}".encode()
    ).decode()

    async def deliver() -> dict[str, str | bool]:
        async with SessionFactory() as db:
            return await process_bepaid_webhook(
                db,
                raw_body=raw_body,
                authorization=f"Basic {authorization}",
                content_signature=signature,
                credential_resolver=context.resolver,
                settings=context.settings,
            )

    responses = await asyncio.gather(*(deliver() for _ in range(100)))
    assert all(response["status"] == "accepted" for response in responses)
    async with SessionFactory() as db:
        assert (
            await db.scalar(
                select(func.count(PaymentEvent.id)).where(
                    PaymentEvent.payment_id == context.payment_id
                )
            )
            == 1
        )
        session = await db.scalar(
            select(WashSession).where(WashSession.payment_id == context.payment_id)
        )
        assert session is not None
        assert (
            await db.scalar(
                select(func.count(EquipmentCommand.id)).where(
                    EquipmentCommand.wash_session_id == session.id
                )
            )
            == 1
        )


@pytest.mark.parametrize("duplicate_header", ["Authorization", "Content-Signature"])
@pytest.mark.asyncio
async def test_duplicate_webhook_authentication_headers_fail_closed(
    duplicate_header: str,
) -> None:
    context = await make_bepaid_webhook_context()
    raw_body = bepaid_webhook_body(context)
    signature = bepaid_signature(context.private_key, raw_body)
    authorization = (
        "Basic "
        + base64.b64encode(
            f"{context.credentials.shop_id}:{context.credentials.secret_key.get_secret_value()}".encode()
        ).decode()
    )
    headers = [
        ("Content-Type", "application/json"),
        ("Authorization", authorization),
        ("Content-Signature", signature),
        (duplicate_header, "attacker-duplicate"),
    ]
    app.dependency_overrides[get_bepaid_webhook_credential_resolver] = lambda: context.resolver
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/api/v1/payments/webhooks/bepaid", content=raw_body, headers=headers
            )
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "webhook_authentication_failed"
    finally:
        app.dependency_overrides.clear()
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, context.payment_id)
        assert payment is not None and payment.status == PaymentStatus.CUSTOMER_ACTION_REQUIRED
        assert not await db.scalar(
            select(func.count(WashSession.id)).where(WashSession.payment_id == context.payment_id)
        )


@pytest.mark.asyncio
async def test_webhook_streaming_limit_stops_before_consuming_remaining_body() -> None:
    request = StreamingRequest([b"a" * 600, b"b" * 600, b"never-consumed"])
    with pytest.raises(DomainError) as error:
        await read_bounded_webhook_body(request, 1024)
    assert error.value.status_code == 413
    assert request.consumed == 2


@pytest.mark.asyncio
async def test_card_and_browser_data_are_not_retained_after_verified_webhook() -> None:
    context = await make_bepaid_webhook_context()
    canaries = {
        "pan": "CANARY_CARD_VALUE_4111111111111111",
        "cvv": "CANARY_CARD_VALUE_999",
        "bin": "CANARY_CARD_VALUE_411111",
        "holder": "CANARY_CARD_VALUE_HOLDER",
        "card_token": "CANARY_CARD_VALUE_TOKEN",
        "billing_address": "CANARY_CARD_VALUE_ADDRESS",
        "email": "CANARY_CARD_VALUE_EMAIL@example.invalid",
        "browser": {"fingerprint": "CANARY_CARD_VALUE_BROWSER"},
    }
    raw_body = bepaid_webhook_body(context, credit_card=canaries, customer=canaries)
    authorization = base64.b64encode(
        f"{context.credentials.shop_id}:{context.credentials.secret_key.get_secret_value()}".encode()
    ).decode()
    async with SessionFactory() as db:
        await process_bepaid_webhook(
            db,
            raw_body=raw_body,
            authorization=f"Basic {authorization}",
            content_signature=bepaid_signature(context.private_key, raw_body),
            credential_resolver=context.resolver,
            settings=context.settings,
        )
    async with SessionFactory() as db:
        event = await db.scalar(
            select(PaymentEvent).where(PaymentEvent.payment_id == context.payment_id)
        )
        audits = list(
            (
                await db.scalars(
                    select(AuditLog).where(
                        AuditLog.entity_id.in_([context.payment_id, event.id if event else uuid4()])
                    )
                )
            ).all()
        )
    persisted = json.dumps(
        {"event": event.raw_payload if event else None, "audits": [audit.data for audit in audits]},
        sort_keys=True,
    )
    assert not any(value in persisted for value in _flatten_strings(canaries))


@pytest.mark.asyncio
async def test_secret_canaries_never_reach_api_logs_audit_or_repr(capsys) -> None:
    context = await make_bepaid_webhook_context()
    canaries = {
        "shop_secret": "CANARY_SHOP_SECRET_8A_DO_NOT_LOG",
        "basic_authorization": "CANARY_BASIC_AUTH_8A_DO_NOT_LOG",
        "webhook_key": "CANARY_WEBHOOK_KEY_8A_DO_NOT_LOG",
        "card_number": "CANARY_CARD_VALUE_8A_DO_NOT_LOG",
    }
    redacted = redact_sensitive_data(canaries)
    assert all(value == "[REDACTED]" for value in redacted.values())

    raw_body = bepaid_webhook_body(context)
    bad_basic = base64.b64encode(
        f"{context.credentials.shop_id}:{canaries['shop_secret']}".encode()
    ).decode()
    app.dependency_overrides[get_bepaid_webhook_credential_resolver] = lambda: context.resolver
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/api/v1/payments/webhooks/bepaid",
                content=raw_body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Basic {bad_basic}",
                    "Content-Signature": bepaid_signature(context.private_key, raw_body),
                },
            )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 401
    async with SessionFactory() as db:
        audits = list((await db.scalars(select(AuditLog))).all())
    surfaces = "\n".join(
        [
            response.text,
            capsys.readouterr().out,
            repr(context.credentials),
            json.dumps([audit.data for audit in audits], sort_keys=True),
            repr(redacted),
        ]
    )
    assert not any(value in surfaces for value in canaries.values())


def _flatten_strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for child in value.values() for item in _flatten_strings(child)]
    return []


@pytest.mark.parametrize(
    ("reason_text", "accepted"),
    [
        ("line1\nFAKE_SECURITY_EVENT=true", False),
        ("column\tFAKE_SECURITY_EVENT", False),
        ("\x1b[31mFAKE_SECURITY_EVENT\x1b[0m", False),
        ("Безопасная причина возврата", True),
        ("x" * 256, False),
    ],
)
def test_refund_support_text_cannot_inject_structured_log_events(
    reason_text: str, accepted: bool
) -> None:
    payload = {"reason_code": "OTHER", "reason_text": reason_text}
    if accepted:
        assert RefundCreate.model_validate(payload).reason_text == reason_text
    else:
        with pytest.raises(ValidationError):
            RefundCreate.model_validate(payload)


@pytest.mark.asyncio
async def test_openapi_has_no_writable_provider_financial_identity() -> None:
    schema = app.openapi()
    payment_properties = schema["components"]["schemas"]["PaymentCreate"]["properties"]
    refund_properties = schema["components"]["schemas"]["RefundCreate"]["properties"]
    forbidden = {
        "provider_account_id",
        "merchant_id",
        "shop_id",
        "provider_transaction_id",
        "capture_uid",
        "refund_uid",
        "RequestID",
        "credential_reference",
        "secret_key",
        "webhook_public_key",
        "status",
    }
    assert forbidden.isdisjoint(payment_properties)
    assert forbidden.isdisjoint(refund_properties)
    paths = schema["paths"]
    assert not any(path.endswith("/capture") or path.endswith("/void") for path in paths)


@pytest.mark.parametrize(
    ("role", "allowed"),
    [
        (UserRole.CLIENT, False),
        (UserRole.OWNER, False),
        (UserRole.MANAGER, False),
        (UserRole.SUPPORT, False),
        (UserRole.PLATFORM_ADMIN, True),
        (UserRole.SUPER_ADMIN, True),
    ],
)
@pytest.mark.asyncio
async def test_refund_endpoint_rbac_matrix(role: UserRole, allowed: bool) -> None:
    context, _ = await make_paid_capture_context()
    actor = await make_refund_actor(role)

    async def current_user() -> User:
        return actor

    app.dependency_overrides[get_current_user] = current_user
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                f"/api/v1/admin/payments/{context.payment_id}/refunds",
                headers={"Idempotency-Key": f"security-refund-{uuid4()}"},
                json={"reason_code": "OTHER"},
            )
        assert response.status_code == (201 if allowed else 403)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_readiness_is_read_only_and_secret_free(monkeypatch: pytest.MonkeyPatch) -> None:
    async def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("readiness attempted a financial operation")

    class ReadyRedis:
        async def ping(self) -> bool:
            return True

    for method in ("create_authorization", "capture", "void_authorization", "refund"):
        monkeypatch.setattr(FakePaymentProvider, method, forbidden)
    monkeypatch.setattr("app.modules.health.router.get_redis", lambda: ReadyRedis())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/ready")
    assert response.status_code == 200
    serialized = response.text.lower()
    assert "secret" not in serialized
    assert "credential" not in serialized
    assert "merchant" not in serialized


async def _pending_operation(
    operation_type: PaymentProviderOperationType,
) -> tuple[BePaidWebhookContext, PaymentProviderOperation]:
    if operation_type == PaymentProviderOperationType.REFUND:
        context, _, _, operation, _ = await make_refund_operation_context()
        return context, operation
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
                db, payment=payment, operation_type=operation_type
            )
        return context, operation


def _successful_result(
    operation_type: PaymentProviderOperationType, amount_minor: int
) -> CaptureResult | VoidResult | RefundResult:
    common: dict[str, object] = {
        "outcome": ProviderOperationOutcome.SUCCEEDED,
        "provider_operation_id": f"security-provider-{uuid4()}",
        "provider_status": "successful",
    }
    if operation_type == PaymentProviderOperationType.CAPTURE:
        return CaptureResult(**common, captured_amount_minor=amount_minor)  # type: ignore[arg-type]
    if operation_type == PaymentProviderOperationType.VOID:
        return VoidResult(**common, voided_amount_minor=amount_minor)  # type: ignore[arg-type]
    return RefundResult(**common, refunded_amount_minor=amount_minor)  # type: ignore[arg-type]


@pytest.mark.payment_crash
@pytest.mark.parametrize("operation_type", list(PaymentProviderOperationType))
@pytest.mark.asyncio
async def test_expired_settlement_lease_rejects_stale_worker_finalize(
    operation_type: PaymentProviderOperationType,
) -> None:
    context, operation = await _pending_operation(operation_type)
    first_db = SessionFactory()
    second_db = SessionFactory()
    try:
        first = PaymentSettlementProcessor(
            first_db,
            credential_resolver=context.resolver,
            settings=context.settings,
            operation_id=operation.id,
        )
        second = PaymentSettlementProcessor(
            second_db,
            credential_resolver=context.resolver,
            settings=context.settings,
            operation_id=operation.id,
        )
        first_claim = await first.claim_next()
        assert first_claim is not None
        async with SessionFactory() as db:
            async with db.begin():
                stored = await db.get(PaymentProviderOperation, operation.id)
                assert stored is not None
                stored.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        second_claim = await second.claim_next()
        assert second_claim is not None
        assert second_claim.claim_token != first_claim.claim_token
        await first._finalize(
            first_claim,
            _successful_result(operation_type, operation.amount_minor),
        )
        async with SessionFactory() as db:
            stored = await db.get(PaymentProviderOperation, operation.id)
            assert stored is not None
            assert stored.status == PaymentProviderOperationStatus.PROCESSING
            assert stored.claim_token == second_claim.claim_token
        await second._finalize(
            second_claim,
            _successful_result(operation_type, operation.amount_minor),
        )
        async with SessionFactory() as db:
            stored = await db.get(PaymentProviderOperation, operation.id)
            assert stored is not None and stored.status == PaymentProviderOperationStatus.SUCCEEDED
    finally:
        await first_db.close()
        await second_db.close()


@pytest.mark.payment_crash
@pytest.mark.asyncio
async def test_expired_reconciliation_lease_rejects_stale_query_finalize() -> None:
    context, operation = await make_unknown_reconciliation_operation(
        PaymentProviderOperationType.CAPTURE
    )
    first_db = SessionFactory()
    second_db = SessionFactory()
    try:
        first = PaymentReconciliationProcessor(
            first_db,
            credential_resolver=context.resolver,
            settings=context.settings,
            operation_id=operation.id,
        )
        second = PaymentReconciliationProcessor(
            second_db,
            credential_resolver=context.resolver,
            settings=context.settings,
            operation_id=operation.id,
        )
        first_claim = await first.claim_next()
        assert first_claim is not None
        async with SessionFactory() as db:
            async with db.begin():
                stored = await db.get(PaymentProviderOperation, operation.id)
                assert stored is not None
                stored.reconciliation_lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        second_claim = await second.claim_next()
        assert second_claim is not None
        candidate = reconciliation_candidate(context, operation)
        await first._finalize_candidates(first_claim, candidates=(candidate,), queried_by_uid=False)
        async with SessionFactory() as db:
            stored = await db.get(PaymentProviderOperation, operation.id)
            assert stored is not None
            assert stored.reconciliation_claim_token == second_claim.claim_token
            assert stored.status == PaymentProviderOperationStatus.UNKNOWN
        await second._finalize_candidates(
            second_claim, candidates=(candidate,), queried_by_uid=False
        )
        async with SessionFactory() as db:
            stored = await db.get(PaymentProviderOperation, operation.id)
            assert stored is not None and stored.status == PaymentProviderOperationStatus.SUCCEEDED
    finally:
        await first_db.close()
        await second_db.close()


@pytest.mark.parametrize("operation_type", list(PaymentProviderOperationType))
@pytest.mark.asyncio
async def test_request_id_safety_window_boundary_never_replaces_identity(
    operation_type: PaymentProviderOperationType,
) -> None:
    context, operation = await _pending_operation(operation_type)
    original_request_id = operation.request_id
    inside = datetime.now(UTC) - timedelta(
        seconds=context.settings.payment_settlement_idempotency_safety_seconds - 1
    )
    async with SessionFactory() as db:
        async with db.begin():
            stored = await db.get(PaymentProviderOperation, operation.id)
            assert stored is not None
            stored.processing_started_at = inside
    async with SessionFactory() as db:
        claim = await PaymentSettlementProcessor(
            db,
            credential_resolver=context.resolver,
            settings=context.settings,
            operation_id=operation.id,
        ).claim_next()
        assert claim is not None and claim.request_id == original_request_id

    async with SessionFactory() as db:
        async with db.begin():
            stored = await db.get(PaymentProviderOperation, operation.id)
            assert stored is not None
            stored.status = PaymentProviderOperationStatus.UNKNOWN
            stored.claim_token = None
            stored.lease_expires_at = None
            stored.available_at = datetime.now(UTC)
            stored.processing_started_at = datetime.now(UTC) - timedelta(
                seconds=context.settings.payment_settlement_idempotency_safety_seconds + 1
            )
    async with SessionFactory() as db:
        claim = await PaymentSettlementProcessor(
            db,
            credential_resolver=context.resolver,
            settings=context.settings,
            operation_id=operation.id,
        ).claim_next()
        assert claim is None
    async with SessionFactory() as db:
        stored = await db.get(PaymentProviderOperation, operation.id)
        assert stored is not None
        assert stored.request_id == original_request_id
        assert stored.reconciliation_status == PaymentReconciliationStatus.PENDING


@pytest.mark.payment_concurrency
@pytest.mark.asyncio
async def test_refund_cancellation_and_worker_claim_are_mutually_exclusive() -> None:
    context, _, refund, operation, actor = await make_refund_operation_context()
    start = asyncio.Event()

    async def claim() -> object:
        await start.wait()
        async with SessionFactory() as db:
            return await PaymentSettlementProcessor(
                db,
                credential_resolver=context.resolver,
                settings=context.settings,
                operation_id=operation.id,
            ).claim_next()

    async def cancel() -> object:
        await start.wait()
        async with SessionFactory() as db:
            try:
                return await cancel_refund(db, refund_id=refund.id, actor=actor)
            except ConflictError as exc:
                return exc

    claim_task = asyncio.create_task(claim())
    cancel_task = asyncio.create_task(cancel())
    start.set()
    claim_result, cancel_result = await asyncio.gather(claim_task, cancel_task)
    async with SessionFactory() as db:
        stored_refund = await db.get(Refund, refund.id)
        stored_operation = await db.get(PaymentProviderOperation, operation.id)
        assert stored_refund is not None and stored_operation is not None
        if stored_refund.status == RefundStatus.CANCELLED:
            assert claim_result is None
            assert stored_operation.status == PaymentProviderOperationStatus.CANCELLED
        else:
            assert claim_result is not None
            assert isinstance(cancel_result, ConflictError)
            assert stored_operation.status == PaymentProviderOperationStatus.PROCESSING


@pytest.mark.asyncio
async def test_capture_void_constraint_and_request_id_uniqueness_fail_closed() -> None:
    context = await make_bepaid_webhook_context()
    await prepare_bepaid_operation(context, PaymentProviderOperationType.CAPTURE)
    async with SessionFactory() as db:
        async with db.begin():
            payment = await db.get(PaymentTransaction, context.payment_id)
            assert payment is not None
            capture = await enqueue_provider_operation(
                db,
                payment=payment,
                operation_type=PaymentProviderOperationType.CAPTURE,
            )
    async with SessionFactory() as db:
        duplicate = PaymentProviderOperation(
            payment_id=context.payment_id,
            provider_account_id=capture.provider_account_id,
            operation_type=PaymentProviderOperationType.VOID,
            request_id=capture.request_id,
            parent_provider_transaction_id=capture.parent_provider_transaction_id,
            provider_tracking_id=str(uuid4()),
            amount_minor=capture.amount_minor,
            currency=capture.currency,
            status=PaymentProviderOperationStatus.PENDING,
        )
        db.add(duplicate)
        with pytest.raises(IntegrityError):
            await db.commit()


@pytest.mark.parametrize("operation_type", list(PaymentProviderOperationType))
@pytest.mark.asyncio
async def test_reconciliation_is_provider_read_only(
    operation_type: PaymentProviderOperationType,
) -> None:
    if operation_type == PaymentProviderOperationType.REFUND:
        context, _, operation = await make_unknown_refund_operation()
    else:
        context, operation = await make_unknown_reconciliation_operation(operation_type)
    candidate = reconciliation_candidate(context, operation)

    class ReadOnlyProvider(FakePaymentProvider):
        async def query_operation_by_uid(self, **kwargs: object):
            return candidate

        async def query_operations_by_tracking_id(self, **kwargs: object):
            return (candidate,)

        async def capture_authorization(self, **kwargs: object):
            raise AssertionError("reconciliation attempted POST capture")

        async def void_authorization(self, **kwargs: object):
            raise AssertionError("reconciliation attempted POST void")

        async def refund(self, **kwargs: object):
            raise AssertionError("reconciliation attempted POST refund")

        async def create_authorization(self, **kwargs: object):
            raise AssertionError("reconciliation attempted POST authorization")

    provider = ReadOnlyProvider()

    async def provider_factory(*args: object, **kwargs: object) -> ReadOnlyProvider:
        return provider

    from app.modules.payments import reconciliation

    original_factory = reconciliation.get_payment_provider_for_account
    reconciliation.get_payment_provider_for_account = provider_factory  # type: ignore[assignment]
    try:
        async with SessionFactory() as db:
            assert await PaymentReconciliationProcessor(
                db,
                credential_resolver=context.resolver,
                settings=context.settings,
                operation_id=operation.id,
            ).process_next()
    finally:
        reconciliation.get_payment_provider_for_account = original_factory
