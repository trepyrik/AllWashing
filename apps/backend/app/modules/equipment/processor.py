from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.correlation import current_or_create_request_id
from app.integrations.equipment.base import EquipmentProvider
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.errors import ProviderError
from app.modules.audit.service import add_audit
from app.modules.car_washes.models import StationStatus, WashStation
from app.modules.equipment.models import EquipmentCommand, EquipmentCommandStatus
from app.modules.payments.invariants import validate_capture_amount
from app.modules.payments.models import PaymentStatus, PaymentTransaction
from app.modules.payments.state_machine import PaymentStateMachine
from app.modules.wash_sessions.models import WashSession, WashSessionStatus

logger = structlog.get_logger()


async def _cancel_authorization(
    db: AsyncSession,
    payment: PaymentTransaction,
    session: WashSession,
    payment_provider: PaymentProvider,
    *,
    reason: str,
) -> None:
    session.status = WashSessionStatus.START_FAILED
    PaymentStateMachine.transition(
        payment,
        expected_status=PaymentStatus.EQUIPMENT_START_PENDING,
        new_status=PaymentStatus.CANCEL_PENDING,
        db=db,
        failure_code=reason,
        failure_message="Equipment could not be started",
    )
    request_id = current_or_create_request_id()
    try:
        result = await payment_provider.void_authorization(
            provider_payment_id=payment.provider_payment_id or "",
            request_id=request_id,
        )
    except ProviderError as exc:
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.CANCEL_PENDING,
            new_status=PaymentStatus.MANUAL_REVIEW,
            db=db,
            failure_code=("provider_state_ambiguous" if exc.ambiguous else exc.code),
            failure_message="Cancellation requires support review",
        )
        logger.warning(
            "payment_authorization_void_provider_error",
            request_id=request_id,
            payment_id=str(payment.id),
            provider_payment_id=payment.provider_payment_id,
            provider_request_id=exc.provider_request_id,
            provider_error=exc.code,
        )
        return
    if result.success:
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.CANCEL_PENDING,
            new_status=PaymentStatus.CANCELLED,
            db=db,
        )
        add_audit(
            db,
            event_type="payment_cancelled",
            entity_type="payment",
            entity_id=payment.id,
            data={"reason": reason},
        )
    else:
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.CANCEL_PENDING,
            new_status=PaymentStatus.MANUAL_REVIEW,
            db=db,
            failure_code="authorization_void_failed",
            failure_message="Cancellation requires support review",
        )


async def process_next_command(
    db: AsyncSession,
    *,
    equipment_provider: EquipmentProvider,
    payment_provider: PaymentProvider,
) -> bool:
    now = datetime.now(UTC)
    async with db.begin():
        command = await db.scalar(
            select(EquipmentCommand)
            .where(
                EquipmentCommand.status == EquipmentCommandStatus.PENDING,
                EquipmentCommand.available_at <= now,
            )
            .order_by(EquipmentCommand.created_at)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if command is None:
            return False
        command.attempt_count += 1
        command.status = EquipmentCommandStatus.DISPATCHED
        session = await db.get(WashSession, command.wash_session_id)
        assert session is not None
        payment = await db.get(PaymentTransaction, session.payment_id)
        assert payment is not None
        if payment.status != PaymentStatus.EQUIPMENT_START_PENDING:
            command.status = EquipmentCommandStatus.CANCELLED
            command.last_error = "payment_state_no_longer_allows_start"
            return True
        if command.expires_at <= now:
            command.status = EquipmentCommandStatus.EXPIRED
            command.last_error = "command_expired"
            await _cancel_authorization(
                db, payment, session, payment_provider, reason="command_expired"
            )
            return True
        result = await equipment_provider.execute_start(command.payload)
        if result.success or result.already_executed:
            command.status = EquipmentCommandStatus.EXECUTED
            command.acknowledged_at = now
            command.executed_at = now
            session.status = WashSessionStatus.STARTED
            session.started_at = now
            station = await db.get(WashStation, command.station_id)
            if station is not None:
                station.status = StationStatus.BUSY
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
            validate_capture_amount(
                authorized_amount_minor=payment.card_amount_minor,
                capture_amount_minor=payment.card_amount_minor,
            )
            request_id = current_or_create_request_id()
            try:
                capture = await payment_provider.capture(
                    provider_payment_id=payment.provider_payment_id or "",
                    amount_minor=payment.card_amount_minor,
                    request_id=request_id,
                )
            except ProviderError as exc:
                PaymentStateMachine.transition(
                    payment,
                    expected_status=PaymentStatus.CAPTURE_PENDING,
                    new_status=PaymentStatus.MANUAL_REVIEW,
                    db=db,
                    failure_code=("provider_state_ambiguous" if exc.ambiguous else exc.code),
                    failure_message="Payment capture requires support review",
                )
                logger.error(
                    "payment_capture_provider_error_after_equipment_start",
                    request_id=request_id,
                    payment_id=str(payment.id),
                    provider_payment_id=payment.provider_payment_id,
                    provider_request_id=exc.provider_request_id,
                    provider_error=exc.code,
                    wash_session_id=str(session.id),
                    station_id=str(command.station_id),
                )
            else:
                _apply_capture_result(db, payment, session, command, capture.success)
            add_audit(
                db,
                event_type="equipment_command_executed",
                entity_type="equipment_command",
                entity_id=command.id,
                data={"already_executed": result.already_executed},
            )
        elif (
            result.retryable
            and command.attempt_count < get_settings().equipment_command_max_attempts
        ):
            command.status = EquipmentCommandStatus.PENDING
            command.available_at = now + timedelta(seconds=1)
            command.last_error = result.code
        else:
            command.status = EquipmentCommandStatus.FAILED
            command.last_error = result.code
            add_audit(
                db,
                event_type="equipment_start_failed",
                entity_type="equipment_command",
                entity_id=command.id,
                data={"reason": result.code},
            )
            await _cancel_authorization(
                db, payment, session, payment_provider, reason=result.code or "equipment_failed"
            )
    return True


def _apply_capture_result(
    db: AsyncSession,
    payment: PaymentTransaction,
    session: WashSession,
    command: EquipmentCommand,
    success: bool,
) -> None:
    if success:
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.CAPTURE_PENDING,
            new_status=PaymentStatus.PAID,
            db=db,
        )
    else:
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.CAPTURE_PENDING,
            new_status=PaymentStatus.MANUAL_REVIEW,
            db=db,
            failure_code="capture_failed_after_start",
            failure_message="Payment capture requires support review",
        )
        logger.error(
            "payment_capture_failed_after_equipment_start",
            payment_id=str(payment.id),
            provider_payment_id=payment.provider_payment_id,
            wash_session_id=str(session.id),
            command_id=str(command.id),
            station_id=str(command.station_id),
        )


async def process_available_commands(
    db: AsyncSession,
    *,
    equipment_provider: EquipmentProvider,
    payment_provider: PaymentProvider,
    limit: int = 100,
) -> int:
    processed = 0
    while processed < limit and await process_next_command(
        db, equipment_provider=equipment_provider, payment_provider=payment_provider
    ):
        processed += 1
    return processed
