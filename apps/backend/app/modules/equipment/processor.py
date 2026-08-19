from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.integrations.equipment.base import EquipmentProvider
from app.modules.audit.service import add_audit
from app.modules.car_washes.models import StationStatus, WashStation
from app.modules.equipment.models import EquipmentCommand, EquipmentCommandStatus
from app.modules.payments.models import PaymentStatus, PaymentTransaction
from app.modules.payments.state_machine import PaymentStateMachine
from app.modules.wash_sessions.models import WashSession, WashSessionStatus


def _mark_cancellation_pending(
    db: AsyncSession,
    payment: PaymentTransaction,
    session: WashSession,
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
    add_audit(
        db,
        event_type="payment_void_deferred",
        entity_type="payment",
        entity_id=payment.id,
        data={"reason": reason},
    )


async def process_next_command(
    db: AsyncSession,
    *,
    equipment_provider: EquipmentProvider,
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
            _mark_cancellation_pending(db, payment, session, reason="command_expired")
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
            _mark_cancellation_pending(
                db, payment, session, reason=result.code or "equipment_failed"
            )
    return True


async def process_available_commands(
    db: AsyncSession,
    *,
    equipment_provider: EquipmentProvider,
    limit: int = 100,
) -> int:
    processed = 0
    while processed < limit and await process_next_command(
        db, equipment_provider=equipment_provider
    ):
        processed += 1
    return processed
