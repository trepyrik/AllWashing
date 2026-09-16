import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.database import SessionFactory
from app.core.errors import ConflictError, ForbiddenError
from app.integrations.equipment.fake import FakeEquipmentProvider
from app.integrations.payment_provider.base import (
    CaptureResult,
    PaymentProvider,
    ProviderOperationOutcome,
    ProviderOperationState,
    ProviderOperationTransaction,
)
from app.integrations.payment_provider.fake import FakePaymentProvider, sign_fake_webhook
from app.main import app
from app.modules.car_washes.models import (
    CarWash,
    Company,
    CompanyStatus,
    StationStatus,
    TariffPlan,
    TariffVersion,
    TariffVersionStatus,
    WashStation,
)
from app.modules.equipment.models import EquipmentCommand, EquipmentCommandType
from app.modules.equipment.processor import process_next_command
from app.modules.payment_accounts.credentials import get_payment_credential_resolver
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payments.models import (
    PaymentProviderOperation,
    PaymentProviderOperationStatus,
    PaymentProviderOperationType,
    PaymentPurpose,
    PaymentStatus,
    PaymentTransaction,
)
from app.modules.payments.provider_operations import PaymentSettlementProcessor, SettlementClaim
from app.modules.payments.reconciliation import (
    PaymentReconciliationProcessor,
    ReconciliationClaim,
)
from app.modules.payments.webhook_service import process_webhook
from app.modules.users.models import User, UserRole
from app.modules.wash_sessions.models import (
    WashSession,
    WashSessionStatus,
    WashSessionTopUp,
    WashSessionTopUpStatus,
)
from app.modules.wash_sessions.schemas import WashSessionTopUpCreate, WashSessionTopUpResponse
from app.modules.wash_sessions.top_up_service import (
    create_top_up,
    get_top_up,
    get_top_up_options,
)

pytestmark = [pytest.mark.integration, pytest.mark.payment_security]


@dataclass(frozen=True)
class ActiveSession:
    session_id: UUID
    user: User
    other_user: User
    account_id: UUID


class RejectingSettlementProcessor(PaymentSettlementProcessor):
    async def _provider_for_claim(self, claim: SettlementClaim) -> PaymentProvider:
        del claim
        return FakePaymentProvider(capture_succeeds=False)


class LostCaptureResponseProvider(FakePaymentProvider):
    async def capture(self, **kwargs: object) -> CaptureResult:
        return CaptureResult(
            outcome=ProviderOperationOutcome.UNKNOWN,
            code="response_lost",
            provider_request_id=str(kwargs["request_id"]),
        )


class LostCaptureSettlementProcessor(PaymentSettlementProcessor):
    async def _provider_for_claim(self, claim: SettlementClaim) -> PaymentProvider:
        del claim
        return LostCaptureResponseProvider()


class ReconciledCaptureProvider(FakePaymentProvider):
    def __init__(self, claim: ReconciliationClaim) -> None:
        super().__init__()
        self.claim = claim

    async def query_operations_by_tracking_id(
        self, *, tracking_id: str, request_id: str
    ) -> tuple[ProviderOperationTransaction, ...]:
        del request_id
        assert tracking_id == self.claim.tracking_id
        return (
            ProviderOperationTransaction(
                provider_operation_id=f"reconciled-capture-{self.claim.operation_id}",
                operation_type="capture",
                status=ProviderOperationState.SUCCESSFUL,
                tracking_id=self.claim.tracking_id,
                parent_uid=self.claim.parent_provider_transaction_id,
                amount_minor=self.claim.amount_minor,
                currency=self.claim.currency,
                test=True,
                merchant_id=self.claim.merchant_id,
            ),
        )


class SuccessfulReconciliationProcessor(PaymentReconciliationProcessor):
    async def _provider_for_claim(self, claim: ReconciliationClaim) -> PaymentProvider:
        return ReconciledCaptureProvider(claim)


async def make_active_session(
    *, status: WashSessionStatus = WashSessionStatus.ACTIVE
) -> ActiveSession:
    async with SessionFactory() as db:
        company = Company(name=f"Top-up Company {uuid4()}", status=CompanyStatus.ACTIVE)
        wash = CarWash(
            company=company,
            name=f"Top-up Wash {uuid4()}",
            city="Minsk",
            address="Top-up test address",
            latitude=53.9,
            longitude=27.56,
        )
        plan = TariffPlan(name="Top-up tariff")
        wash.tariff_plans = [plan]
        tariff = TariffVersion(
            version=1,
            status=TariffVersionStatus.PUBLISHED,
            effective_from=datetime.now(UTC),
        )
        plan.versions = [tariff]
        station = WashStation(
            number=1,
            name="Top-up station",
            status=StationStatus.BUSY,
            supports_add_credit=True,
        )
        wash.stations = [station]
        user = User(phone=f"+37529{uuid4().int % 10_000_000:07d}", role=UserRole.CLIENT)
        other = User(phone=f"+37533{uuid4().int % 10_000_000:07d}", role=UserRole.CLIENT)
        db.add_all([wash, user, other])
        await db.flush()
        station.active_tariff_version_id = tariff.id
        account = PaymentProviderAccount(
            company_id=company.id,
            provider="fake",
            provider_mode=PaymentProviderAccountMode.SANDBOX,
            external_merchant_id=f"topup_merchant_{uuid4()}",
            credential_reference="fake/test",
            status=PaymentProviderAccountStatus.ACTIVE,
            is_default=True,
            activated_at=datetime.now(UTC),
        )
        db.add(account)
        await db.flush()
        payment = PaymentTransaction(
            user_id=user.id,
            company_id=company.id,
            car_wash_id=wash.id,
            station_id=station.id,
            reservation_id=None,
            tariff_version_id=tariff.id,
            provider="fake",
            provider_account_id=account.id,
            provider_merchant_id=account.external_merchant_id,
            provider_payment_id=f"initial-{uuid4()}",
            provider_transaction_id=f"initial-auth-{uuid4()}",
            amount_minor=1000,
            bonus_amount_minor=0,
            card_amount_minor=1000,
            currency="BYN",
            status=PaymentStatus.PAID,
            purpose=PaymentPurpose.WASH_START,
            idempotency_key=f"initial-{uuid4()}",
            request_hash="a" * 64,
            payment_method="card",
            save_card=False,
        )
        db.add(payment)
        await db.flush()
        session = WashSession(
            payment_id=payment.id,
            user_id=user.id,
            station_id=station.id,
            tariff_version_id=tariff.id,
            status=status,
            initial_credit_minor=1000,
            top_up_credit_minor=0,
            consumed_amount_minor=200,
            remaining_credit_minor=800,
            started_at=datetime.now(UTC),
        )
        db.add(session)
        await db.commit()
        return ActiveSession(session.id, user, other, account.id)


async def create(
    domain: ActiveSession, *, key: str = "topup-idempotency-0001", amount: int = 1000
) -> WashSessionTopUpResponse:
    async with SessionFactory() as db:
        return await create_top_up(
            db,
            session_id=domain.session_id,
            user=domain.user,
            payload=WashSessionTopUpCreate(amount_minor=amount),
            idempotency_key=key,
            provider=FakePaymentProvider(),
        )


async def authorize_top_up(
    payment_id: UUID, *, delta: int = 0, event_id: str | None = None
) -> None:
    async with SessionFactory() as db:
        payment = await db.get(PaymentTransaction, payment_id)
        assert payment is not None
        body, signature = sign_fake_webhook(
            {
                "event_id": event_id or str(uuid4()),
                "provider_payment_id": payment.provider_payment_id,
                "provider_transaction_id": f"topup-auth-{payment.id}",
                "event_type": "authorization.succeeded",
                "amount_minor": payment.amount_minor + delta,
                "currency": payment.currency,
            }
        )
        await db.rollback()
        await process_webhook(
            db,
            provider=FakePaymentProvider(),
            raw_body=body,
            signature=signature,
        )


async def command_and_operation(
    payment_id: UUID,
) -> tuple[WashSessionTopUp, EquipmentCommand, PaymentProviderOperation | None]:
    async with SessionFactory() as db:
        top_up = await db.scalar(
            select(WashSessionTopUp).where(WashSessionTopUp.payment_id == payment_id)
        )
        assert top_up is not None and top_up.equipment_command_id is not None
        command = await db.get(EquipmentCommand, top_up.equipment_command_id)
        operation = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.payment_id == payment_id
            )
        )
        assert command is not None
        return top_up, command, operation


async def settle(payment_id: UUID) -> PaymentProviderOperation:
    async with SessionFactory() as db:
        operation = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.payment_id == payment_id
            )
        )
        assert operation is not None
        operation_id = operation.id
        await db.rollback()
        assert await PaymentSettlementProcessor(
            db,
            credential_resolver=get_payment_credential_resolver(),
            operation_id=operation_id,
        ).process_next()
        await db.refresh(operation)
        return operation


@pytest.mark.asyncio
async def test_top_up_creation_is_session_owned_provider_neutral_and_idempotent() -> None:
    domain = await make_active_session()
    async with SessionFactory() as db:
        options = await get_top_up_options(db, session_id=domain.session_id, user=domain.user)
        assert options.currency == "BYN"
        assert options.amounts_minor == [500, 1000, 1500, 2000]
    first = await create(domain)
    repeated = await create(domain)
    assert repeated.id == first.id
    assert repeated.payment_id == first.payment_id
    assert first.checkout_url and first.checkout_url.startswith("/api/v1/dev/fake-payments/")
    async with SessionFactory() as db:
        top_up = await db.get(WashSessionTopUp, first.id)
        payment = await db.get(PaymentTransaction, first.payment_id)
        assert top_up is not None and payment is not None
        assert payment.purpose == PaymentPurpose.SESSION_TOP_UP
        assert payment.wash_session_id == domain.session_id
        assert payment.reservation_id is None
        assert payment.provider_account_id == domain.account_id
        assert payment.amount_minor == top_up.amount_minor == 1000
        assert payment.currency == top_up.currency == "BYN"
        assert payment.save_card is False
        assert (
            await db.scalar(
                select(func.count(WashSessionTopUp.id)).where(WashSessionTopUp.id == first.id)
            )
            == 1
        )
    with pytest.raises(ConflictError, match="another payload"):
        await create(domain, amount=500)
    with pytest.raises(ConflictError, match="Another top-up"):
        await create(domain, key="topup-idempotency-0002")


@pytest.mark.asyncio
async def test_top_up_rejects_ineligible_cross_user_invalid_amount_and_client_injection() -> None:
    completed = await make_active_session(status=WashSessionStatus.COMPLETED)
    with pytest.raises(ConflictError, match="cannot receive credit"):
        await create(completed)
    active = await make_active_session()
    async with SessionFactory() as db:
        with pytest.raises(ForbiddenError):
            await get_top_up_options(db, session_id=active.session_id, user=active.other_user)
    with pytest.raises(ConflictError, match="not allowed"):
        await create(active, amount=700)
    with pytest.raises(ValidationError):
        WashSessionTopUpCreate.model_validate(
            {"amount_minor": 1000, "merchant_id": "attacker", "currency": "USD"}
        )


@pytest.mark.asyncio
async def test_authorization_does_not_credit_and_trusted_webhook_creates_one_safe_command() -> None:
    domain = await make_active_session()
    response = await create(domain)
    async with SessionFactory() as db:
        session = await db.get(WashSession, domain.session_id)
        assert session is not None and session.top_up_credit_minor == 0
    event_id = str(uuid4())
    await authorize_top_up(response.payment_id, event_id=event_id)
    await authorize_top_up(response.payment_id, event_id=event_id)
    top_up, command, operation = await command_and_operation(response.payment_id)
    assert top_up.status == WashSessionTopUpStatus.CREDIT_PENDING
    assert command.command_type == EquipmentCommandType.ADD_CREDIT
    assert set(command.payload) == {
        "command_id",
        "wash_session_id",
        "station_id",
        "amount_minor",
        "top_up_id",
        "created_at",
        "expires_at",
        "idempotency_key",
        "request_id",
    }
    assert operation is None
    async with SessionFactory() as db:
        assert (
            await db.scalar(
                select(func.count(EquipmentCommand.id)).where(EquipmentCommand.id == command.id)
            )
            == 1
        )
        session = await db.get(WashSession, domain.session_id)
        assert session is not None and session.top_up_credit_minor == 0


@pytest.mark.asyncio
async def test_success_applies_credit_once_then_captures_and_settles() -> None:
    domain = await make_active_session()
    response = await create(domain)
    await authorize_top_up(response.payment_id)
    top_up, command, _ = await command_and_operation(response.payment_id)
    async with SessionFactory() as db:
        assert await process_next_command(
            db, equipment_provider=FakeEquipmentProvider(), command_id=command.id
        )
        assert not await process_next_command(
            db, equipment_provider=FakeEquipmentProvider(), command_id=command.id
        )
    top_up, command, operation = await command_and_operation(response.payment_id)
    assert top_up.status == WashSessionTopUpStatus.CAPTURE_PENDING
    assert (
        operation is not None and operation.operation_type == PaymentProviderOperationType.CAPTURE
    )
    async with SessionFactory() as db:
        session = await db.get(WashSession, domain.session_id)
        assert session is not None
        assert session.top_up_credit_minor == 1000
        assert session.remaining_credit_minor == 1800
        assert session.credit_is_consistent()
    completed = await settle(response.payment_id)
    assert completed.status == PaymentProviderOperationStatus.SUCCEEDED
    async with SessionFactory() as db:
        stored = await db.get(WashSessionTopUp, top_up.id)
        payment = await db.get(PaymentTransaction, response.payment_id)
        session = await db.get(WashSession, domain.session_id)
        assert stored is not None and stored.status == WashSessionTopUpStatus.SETTLED
        assert payment is not None and payment.status == PaymentStatus.PAID
        assert session is not None and session.top_up_credit_minor == 1000


@pytest.mark.asyncio
async def test_definitive_non_execution_voids_without_credit() -> None:
    domain = await make_active_session()
    response = await create(domain)
    await authorize_top_up(response.payment_id)
    _, command, _ = await command_and_operation(response.payment_id)
    async with SessionFactory() as db:
        await process_next_command(
            db, equipment_provider=FakeEquipmentProvider("station_busy"), command_id=command.id
        )
    top_up, _, operation = await command_and_operation(response.payment_id)
    assert top_up.status == WashSessionTopUpStatus.CANCEL_PENDING
    assert operation is not None and operation.operation_type == PaymentProviderOperationType.VOID
    await settle(response.payment_id)
    async with SessionFactory() as db:
        session = await db.get(WashSession, domain.session_id)
        stored = await db.get(WashSessionTopUp, top_up.id)
        assert session is not None and session.top_up_credit_minor == 0
        assert stored is not None and stored.status == WashSessionTopUpStatus.CANCELLED


@pytest.mark.asyncio
async def test_unknown_equipment_is_manual_review_without_credit_capture_void_or_retry() -> None:
    domain = await make_active_session()
    response = await create(domain)
    await authorize_top_up(response.payment_id)
    _, command, _ = await command_and_operation(response.payment_id)
    provider = FakeEquipmentProvider("acknowledgement_lost")
    async with SessionFactory() as db:
        await process_next_command(db, equipment_provider=provider, command_id=command.id)
        assert not await process_next_command(
            db, equipment_provider=provider, command_id=command.id
        )
        operation_count = await db.scalar(
            select(func.count(PaymentProviderOperation.id)).where(
                PaymentProviderOperation.payment_id == response.payment_id
            )
        )
        session = await db.get(WashSession, domain.session_id)
        payment = await db.get(PaymentTransaction, response.payment_id)
        top_up = await db.get(WashSessionTopUp, response.id)
        assert operation_count == 0
        assert session is not None and session.top_up_credit_minor == 0
        assert session.status == WashSessionStatus.RECONCILIATION_REQUIRED
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert top_up is not None and top_up.status == WashSessionTopUpStatus.MANUAL_REVIEW


@pytest.mark.asyncio
async def test_capture_rejection_keeps_applied_physical_credit_in_manual_review() -> None:
    domain2 = await make_active_session()
    response2 = await create(domain2)
    await authorize_top_up(response2.payment_id)
    _, command2, _ = await command_and_operation(response2.payment_id)
    async with SessionFactory() as db:
        await process_next_command(
            db, equipment_provider=FakeEquipmentProvider(), command_id=command2.id
        )
        operation2 = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.payment_id == response2.payment_id
            )
        )
        assert operation2 is not None
        operation_id = operation2.id
        await db.rollback()
        processor = RejectingSettlementProcessor(
            db,
            credential_resolver=get_payment_credential_resolver(),
            operation_id=operation_id,
        )
        await processor.process_next()
        session = await db.get(WashSession, domain2.session_id)
        payment = await db.get(PaymentTransaction, response2.payment_id)
        top_up = await db.get(WashSessionTopUp, response2.id)
        assert session is not None and session.top_up_credit_minor == 1000
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert top_up is not None and top_up.status == WashSessionTopUpStatus.MANUAL_REVIEW


@pytest.mark.asyncio
async def test_capture_response_loss_reconciles_without_reapplying_credit() -> None:
    domain = await make_active_session()
    response = await create(domain)
    await authorize_top_up(response.payment_id)
    _, command, _ = await command_and_operation(response.payment_id)
    async with SessionFactory() as db:
        await process_next_command(
            db, equipment_provider=FakeEquipmentProvider(), command_id=command.id
        )
        operation = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.payment_id == response.payment_id
            )
        )
        assert operation is not None
        operation_id = operation.id
        await db.rollback()
        assert await LostCaptureSettlementProcessor(
            db,
            credential_resolver=get_payment_credential_resolver(),
            operation_id=operation_id,
        ).process_next()
        await db.refresh(operation)
        assert operation.status == PaymentProviderOperationStatus.UNKNOWN
        await db.rollback()
        assert await SuccessfulReconciliationProcessor(
            db,
            credential_resolver=get_payment_credential_resolver(),
            operation_id=operation_id,
        ).process_next()
        session = await db.get(WashSession, domain.session_id)
        payment = await db.get(PaymentTransaction, response.payment_id)
        top_up = await db.get(WashSessionTopUp, response.id)
        assert session is not None and session.top_up_credit_minor == 1000
        assert payment is not None and payment.status == PaymentStatus.PAID
        assert top_up is not None and top_up.status == WashSessionTopUpStatus.SETTLED


@pytest.mark.asyncio
async def test_multiple_sequential_topups_sum_and_concurrent_replays_create_one() -> None:
    domain = await make_active_session()
    results = await asyncio.gather(*(create(domain) for _ in range(10)))
    assert len({item.id for item in results}) == 1
    first = results[0]
    await authorize_top_up(first.payment_id)
    _, command, _ = await command_and_operation(first.payment_id)
    async with SessionFactory() as db:
        await process_next_command(
            db, equipment_provider=FakeEquipmentProvider(), command_id=command.id
        )
    await settle(first.payment_id)
    second = await create(domain, key="topup-idempotency-second", amount=500)
    await authorize_top_up(second.payment_id)
    _, second_command, _ = await command_and_operation(second.payment_id)
    async with SessionFactory() as db:
        await process_next_command(
            db, equipment_provider=FakeEquipmentProvider(), command_id=second_command.id
        )
    await settle(second.payment_id)
    async with SessionFactory() as db:
        session = await db.get(WashSession, domain.session_id)
        assert session is not None
        assert session.top_up_credit_minor == 1500
        assert session.remaining_credit_minor == 2300
        assert session.credit_is_consistent()
        assert (
            await db.scalar(
                select(func.count(WashSessionTopUp.id)).where(
                    WashSessionTopUp.wash_session_id == domain.session_id
                )
            )
            == 2
        )
        assert (
            await db.scalar(
                select(func.count(PaymentTransaction.id)).where(
                    PaymentTransaction.wash_session_id == domain.session_id,
                    PaymentTransaction.purpose == PaymentPurpose.SESSION_TOP_UP,
                )
            )
            == 2
        )


@pytest.mark.asyncio
async def test_safe_status_read_has_no_provider_or_merchant_fields() -> None:
    domain = await make_active_session()
    response = await create(domain)
    async with SessionFactory() as db:
        safe = await get_top_up(
            db, session_id=domain.session_id, top_up_id=response.id, user=domain.user
        )
    body = safe.model_dump(mode="json")
    assert set(body) == {
        "id",
        "payment_id",
        "status",
        "amount_minor",
        "currency",
        "checkout_url",
        "expires_at",
    }
    assert not any("merchant" in key or "provider" in key or "request" in key for key in body)


def test_top_up_openapi_accepts_only_amount_and_never_raw_card_or_routing_fields() -> None:
    schema = app.openapi()
    request_schema = schema["components"]["schemas"]["WashSessionTopUpCreate"]
    assert set(request_schema["properties"]) == {"amount_minor"}
    serialized = str(request_schema)
    for forbidden in (
        "card_number",
        "pan",
        "cvv",
        "cvc",
        "expiry",
        "merchant_id",
        "provider_account_id",
        "station_id",
        "user_id",
        "currency",
    ):
        assert forbidden not in serialized.lower()


@pytest.mark.asyncio
async def test_forged_amount_webhook_never_applies_or_requests_credit() -> None:
    domain = await make_active_session()
    response = await create(domain)
    await authorize_top_up(response.payment_id, delta=1)
    async with SessionFactory() as db:
        session = await db.get(WashSession, domain.session_id)
        payment = await db.get(PaymentTransaction, response.payment_id)
        top_up = await db.get(WashSessionTopUp, response.id)
        commands = await db.scalar(
            select(func.count(EquipmentCommand.id)).where(
                EquipmentCommand.wash_session_id == domain.session_id,
                EquipmentCommand.command_type == EquipmentCommandType.ADD_CREDIT,
            )
        )
        assert session is not None and session.top_up_credit_minor == 0
        assert payment is not None and payment.status == PaymentStatus.MANUAL_REVIEW
        assert top_up is not None and top_up.status == WashSessionTopUpStatus.MANUAL_REVIEW
        assert commands == 0


@pytest.mark.asyncio
async def test_session_end_before_dispatch_voids_without_sending_add_credit() -> None:
    domain = await make_active_session()
    response = await create(domain)
    await authorize_top_up(response.payment_id)
    _, command, _ = await command_and_operation(response.payment_id)
    async with SessionFactory() as db:
        async with db.begin():
            session = await db.get(WashSession, domain.session_id, with_for_update=True)
            assert session is not None
            session.status = WashSessionStatus.COMPLETED
            session.finished_at = datetime.now(UTC)
        provider = FakeEquipmentProvider()
        assert await process_next_command(db, equipment_provider=provider, command_id=command.id)
        assert provider.executed_keys == set()
        operation = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.payment_id == response.payment_id
            )
        )
        session = await db.get(WashSession, domain.session_id)
        assert (
            operation is not None and operation.operation_type == PaymentProviderOperationType.VOID
        )
        assert session is not None and session.top_up_credit_minor == 0
