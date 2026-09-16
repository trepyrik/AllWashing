from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.integrations.equipment.base import (
    EquipmentExecutionOutcome,
    EquipmentProvider,
    EquipmentResult,
)
from app.modules.audit.service import add_audit
from app.modules.car_washes.models import StationStatus, WashStation
from app.modules.equipment.models import (
    EquipmentCommand,
    EquipmentCommandStatus,
    EquipmentCommandType,
)
from app.modules.payments.models import (
    PaymentProviderOperationType,
    PaymentStatus,
    PaymentTransaction,
)
from app.modules.payments.provider_operations import enqueue_provider_operation
from app.modules.payments.state_machine import PaymentStateMachine
from app.modules.wash_sessions.models import (
    WashSession,
    WashSessionStatus,
    WashSessionTopUp,
    WashSessionTopUpStatus,
)


@dataclass(frozen=True)
class EquipmentClaim:
    command_id: UUID
    command_type: EquipmentCommandType
    payload: dict[str, Any]


async def _queue_void(
    db: AsyncSession,
    payment: PaymentTransaction,
    session: WashSession,
    *,
    reason: str,
    top_up: WashSessionTopUp | None = None,
) -> None:
    if top_up is None:
        session.status = WashSessionStatus.START_FAILED
    else:
        top_up.status = WashSessionTopUpStatus.CANCEL_PENDING
    PaymentStateMachine.transition(
        payment,
        expected_status=PaymentStatus.EQUIPMENT_START_PENDING,
        new_status=PaymentStatus.CANCEL_PENDING,
        db=db,
        failure_code=reason,
        failure_message="Equipment was definitively not started",
    )
    await enqueue_provider_operation(
        db,
        payment=payment,
        operation_type=PaymentProviderOperationType.VOID,
    )
    if top_up is not None:
        add_audit(
            db,
            event_type="WASH_TOPUP_CANCEL_PENDING",
            entity_type="wash_session_top_up",
            entity_id=top_up.id,
            actor_user_id=payment.user_id,
            data={"top_up_id": str(top_up.id), "payment_id": str(payment.id)},
        )


def _mark_unknown_execution(
    db: AsyncSession,
    command: EquipmentCommand,
    payment: PaymentTransaction,
    session: WashSession,
    *,
    reason: str,
    top_up: WashSessionTopUp | None = None,
) -> None:
    command.status = EquipmentCommandStatus.FAILED
    command.execution_outcome = EquipmentExecutionOutcome.UNKNOWN_EXECUTION_STATE
    command.last_error = reason
    session.status = WashSessionStatus.RECONCILIATION_REQUIRED
    if top_up is not None:
        top_up.status = WashSessionTopUpStatus.MANUAL_REVIEW
    PaymentStateMachine.transition(
        payment,
        expected_status=PaymentStatus.EQUIPMENT_START_PENDING,
        new_status=PaymentStatus.MANUAL_REVIEW,
        db=db,
        failure_code="equipment_execution_unknown",
        failure_message="Equipment execution requires support review",
    )
    add_audit(
        db,
        event_type="equipment_execution_unknown",
        entity_type="equipment_command",
        entity_id=command.id,
        actor_user_id=payment.user_id,
        data={"reason": reason, "outcome": command.execution_outcome.value},
    )


async def _claim_next_command(
    db: AsyncSession, *, command_id: UUID | None = None, newest_first: bool = False
) -> tuple[bool, EquipmentClaim | None]:
    now = datetime.now(UTC)
    stale_before = now - timedelta(seconds=get_settings().equipment_command_claim_seconds)
    statement = select(EquipmentCommand).where(
        or_(
            (
                (EquipmentCommand.status == EquipmentCommandStatus.PENDING)
                & (EquipmentCommand.available_at <= now)
            ),
            (
                (EquipmentCommand.status == EquipmentCommandStatus.DISPATCHED)
                & (EquipmentCommand.updated_at <= stale_before)
            ),
        )
    )
    if command_id is not None:
        statement = statement.where(EquipmentCommand.id == command_id)
    order = (
        (EquipmentCommand.available_at.desc(), EquipmentCommand.created_at.desc())
        if newest_first
        else (EquipmentCommand.available_at, EquipmentCommand.created_at)
    )
    command = await db.scalar(statement.order_by(*order).with_for_update(skip_locked=True).limit(1))
    if command is None:
        return False, None

    session = await db.scalar(
        select(WashSession).where(WashSession.id == command.wash_session_id).with_for_update()
    )
    if session is None:
        command.status = EquipmentCommandStatus.CANCELLED
        command.last_error = "wash_session_missing"
        return True, None
    station = await db.get(WashStation, command.station_id)
    if station is None:
        command.status = EquipmentCommandStatus.CANCELLED
        command.last_error = "station_missing"
        return True, None
    top_up = None
    if command.command_type == EquipmentCommandType.ADD_CREDIT:
        top_up = await db.scalar(
            select(WashSessionTopUp)
            .where(WashSessionTopUp.equipment_command_id == command.id)
            .with_for_update()
        )
    payment_id = top_up.payment_id if top_up is not None else session.payment_id
    payment = await db.scalar(
        select(PaymentTransaction).where(PaymentTransaction.id == payment_id).with_for_update()
    )
    if payment is None:
        command.status = EquipmentCommandStatus.CANCELLED
        command.last_error = "payment_missing"
        return True, None
    if payment.status != PaymentStatus.EQUIPMENT_START_PENDING or (
        command.command_type == EquipmentCommandType.ADD_CREDIT
        and (top_up is None or top_up.status != WashSessionTopUpStatus.CREDIT_PENDING)
    ):
        command.status = EquipmentCommandStatus.CANCELLED
        command.last_error = "payment_state_no_longer_allows_start"
        return True, None

    if top_up is not None:
        if (
            session.status
            not in {WashSessionStatus.STARTED, WashSessionStatus.ACTIVE, WashSessionStatus.PAUSED}
            or station is None
            or station.status != StationStatus.BUSY
            or not station.supports_add_credit
        ):
            command.status = EquipmentCommandStatus.CANCELLED
            command.execution_outcome = EquipmentExecutionOutcome.DEFINITIVELY_NOT_EXECUTED
            command.last_error = "session_ended_before_add_credit"
            await _queue_void(
                db,
                payment,
                session,
                reason="session_ended_before_add_credit",
                top_up=top_up,
            )
            return True, None

    command.payload = {
        **command.payload,
        # The mapping is server-owned; clients never select a controller channel.
        "controller_station_id": station.controller_station_id,
    }

    if command.status == EquipmentCommandStatus.DISPATCHED:
        _mark_unknown_execution(
            db,
            command,
            payment,
            session,
            reason="equipment_dispatch_lease_expired",
            top_up=top_up,
        )
        return True, None
    if command.expires_at <= now:
        command.status = EquipmentCommandStatus.EXPIRED
        command.execution_outcome = EquipmentExecutionOutcome.DEFINITIVELY_NOT_EXECUTED
        command.last_error = "command_expired_before_dispatch"
        await _queue_void(
            db,
            payment,
            session,
            reason="command_expired_before_dispatch",
            top_up=top_up,
        )
        add_audit(
            db,
            event_type="equipment_execution_definitively_failed",
            entity_type="equipment_command",
            entity_id=command.id,
            actor_user_id=payment.user_id,
            data={"reason": command.last_error},
        )
        return True, None

    command.attempt_count += 1
    command.status = EquipmentCommandStatus.DISPATCHED
    command.updated_at = now
    command.last_error = None
    return True, EquipmentClaim(
        command_id=command.id,
        command_type=command.command_type,
        payload=dict(command.payload),
    )


async def _finalize_command(
    db: AsyncSession, claim: EquipmentClaim, result: EquipmentResult
) -> None:
    now = datetime.now(UTC)
    command = await db.scalar(
        select(EquipmentCommand).where(EquipmentCommand.id == claim.command_id).with_for_update()
    )
    if command is None or command.status != EquipmentCommandStatus.DISPATCHED:
        return
    session = await db.scalar(
        select(WashSession).where(WashSession.id == command.wash_session_id).with_for_update()
    )
    if session is None:
        command.status = EquipmentCommandStatus.FAILED
        command.last_error = "wash_session_missing_after_dispatch"
        return
    top_up = None
    if command.command_type == EquipmentCommandType.ADD_CREDIT:
        top_up = await db.scalar(
            select(WashSessionTopUp)
            .where(WashSessionTopUp.equipment_command_id == command.id)
            .with_for_update()
        )
    payment_id = top_up.payment_id if top_up is not None else session.payment_id
    payment = await db.scalar(
        select(PaymentTransaction).where(PaymentTransaction.id == payment_id).with_for_update()
    )
    if payment is None:
        command.status = EquipmentCommandStatus.FAILED
        command.last_error = "payment_missing_after_dispatch"
        return
    if payment.status != PaymentStatus.EQUIPMENT_START_PENDING or (
        command.command_type == EquipmentCommandType.ADD_CREDIT
        and (top_up is None or top_up.status != WashSessionTopUpStatus.CREDIT_PENDING)
    ):
        command.status = EquipmentCommandStatus.FAILED
        command.last_error = "payment_state_changed_during_dispatch"
        return

    command.execution_outcome = result.outcome
    command.last_error = result.code
    if result.outcome in {
        EquipmentExecutionOutcome.EXECUTED,
        EquipmentExecutionOutcome.ALREADY_EXECUTED,
    }:
        command.status = EquipmentCommandStatus.EXECUTED
        command.acknowledged_at = now
        command.executed_at = now
        if top_up is None:
            session.status = WashSessionStatus.STARTED
            session.started_at = now
            station = await db.get(WashStation, command.station_id)
            if station is not None:
                station.status = StationStatus.BUSY
        else:
            session.top_up_credit_minor += top_up.amount_minor
            session.remaining_credit_minor += top_up.amount_minor
            top_up.credit_applied_at = now
            top_up.status = WashSessionTopUpStatus.CREDIT_APPLIED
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
        await enqueue_provider_operation(
            db,
            payment=payment,
            operation_type=PaymentProviderOperationType.CAPTURE,
        )
        if top_up is not None:
            top_up.status = WashSessionTopUpStatus.CAPTURE_PENDING
            add_audit(
                db,
                event_type="WASH_TOPUP_CREDIT_APPLIED",
                entity_type="wash_session_top_up",
                entity_id=top_up.id,
                actor_user_id=payment.user_id,
                data={
                    "top_up_id": str(top_up.id),
                    "payment_id": str(payment.id),
                    "wash_session_id": str(session.id),
                    "amount_minor": top_up.amount_minor,
                    "equipment_command_id": str(command.id),
                },
            )
        add_audit(
            db,
            event_type="equipment_execution_confirmed",
            entity_type="equipment_command",
            entity_id=command.id,
            actor_user_id=payment.user_id,
            data={"outcome": result.outcome.value},
        )
        return

    if result.outcome == EquipmentExecutionOutcome.RETRYABLE_NOT_EXECUTED:
        settings = get_settings()
        if (
            command.attempt_count < settings.equipment_command_max_attempts
            and command.expires_at > now
        ):
            command.status = EquipmentCommandStatus.PENDING
            command.available_at = now + timedelta(seconds=min(2**command.attempt_count, 10))
            add_audit(
                db,
                event_type="equipment_retry_scheduled",
                entity_type="equipment_command",
                entity_id=command.id,
                actor_user_id=payment.user_id,
                data={"reason": result.code, "attempt_count": command.attempt_count},
            )
            return
        command.execution_outcome = EquipmentExecutionOutcome.DEFINITIVELY_NOT_EXECUTED
        command.status = EquipmentCommandStatus.FAILED
        await _queue_void(
            db,
            payment,
            session,
            reason=result.code or "equipment_retries_exhausted",
            top_up=top_up,
        )
        add_audit(
            db,
            event_type="equipment_execution_definitively_failed",
            entity_type="equipment_command",
            entity_id=command.id,
            actor_user_id=payment.user_id,
            data={"reason": result.code, "attempt_count": command.attempt_count},
        )
        return

    if result.outcome == EquipmentExecutionOutcome.DEFINITIVELY_NOT_EXECUTED:
        command.status = EquipmentCommandStatus.FAILED
        await _queue_void(
            db,
            payment,
            session,
            reason=result.code or "equipment_not_executed",
            top_up=top_up,
        )
        add_audit(
            db,
            event_type="equipment_execution_definitively_failed",
            entity_type="equipment_command",
            entity_id=command.id,
            actor_user_id=payment.user_id,
            data={"reason": result.code},
        )
        return

    _mark_unknown_execution(
        db,
        command,
        payment,
        session,
        reason=result.code or "equipment_execution_unknown",
        top_up=top_up,
    )


async def process_next_command(
    db: AsyncSession,
    *,
    equipment_provider: EquipmentProvider,
    command_id: UUID | None = None,
    newest_first: bool = False,
) -> bool:
    async with db.begin():
        found, claim = await _claim_next_command(
            db, command_id=command_id, newest_first=newest_first
        )
    if not found:
        return False
    if claim is None:
        return True

    try:
        if claim.command_type == EquipmentCommandType.ADD_CREDIT:
            result = await equipment_provider.execute_add_credit(claim.payload)
        else:
            result = await equipment_provider.execute_start(claim.payload)
    except Exception:  # A send without a trusted response is necessarily ambiguous.
        result = EquipmentResult(
            outcome=EquipmentExecutionOutcome.UNKNOWN_EXECUTION_STATE,
            code="equipment_provider_error",
        )
    async with db.begin():
        await _finalize_command(db, claim, result)
    return True


async def process_available_commands(
    db: AsyncSession,
    *,
    equipment_provider: EquipmentProvider,
    limit: int = 100,
    newest_first: bool = False,
) -> int:
    processed = 0
    while processed < limit and await process_next_command(
        db, equipment_provider=equipment_provider, newest_first=newest_first
    ):
        processed += 1
    return processed
