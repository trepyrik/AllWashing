from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Select, exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.errors import ForbiddenError
from app.modules.audit.service import add_audit
from app.modules.car_washes.models import CompanyUser
from app.modules.equipment.models import (
    EquipmentCommand,
    EquipmentCommandStatus,
    EquipmentCommandType,
)
from app.modules.payments.models import PaymentStatus, PaymentTransaction
from app.modules.payments.state_machine import PaymentStateMachine
from app.modules.users.models import User, UserRole
from app.modules.wash_sessions.models import WashSession, WashSessionStatus
from app.modules.wash_sessions.schemas import WashSessionResponse


async def create_initial_session_and_command(
    db: AsyncSession, payment: PaymentTransaction
) -> tuple[WashSession, EquipmentCommand]:
    existing = await db.scalar(select(WashSession).where(WashSession.payment_id == payment.id))
    if existing:
        command = await db.scalar(
            select(EquipmentCommand).where(EquipmentCommand.wash_session_id == existing.id)
        )
        assert command is not None
        return existing, command
    now = datetime.now(UTC)
    session = WashSession(
        payment_id=payment.id,
        user_id=payment.user_id,
        station_id=payment.station_id,
        tariff_version_id=payment.tariff_version_id,
        status=WashSessionStatus.START_PENDING,
        initial_credit_minor=payment.amount_minor,
        top_up_credit_minor=0,
        consumed_amount_minor=0,
        remaining_credit_minor=payment.amount_minor,
    )
    db.add(session)
    await db.flush()
    command_id = uuid4()
    expires_at = now + timedelta(seconds=get_settings().equipment_command_ttl_seconds)
    idempotency_key = f"wash-session:{session.id}:start"
    payload = {
        "command_id": str(command_id),
        "wash_session_id": str(session.id),
        "station_id": str(payment.station_id),
        "amount_minor": payment.amount_minor,
        "tariff_version_id": str(payment.tariff_version_id),
        "created_at": now.isoformat(),
        "expires_at": expires_at.isoformat(),
        "idempotency_key": idempotency_key,
        "request_id": f"equipment:{command_id}",
    }
    command = EquipmentCommand(
        id=command_id,
        wash_session_id=session.id,
        station_id=payment.station_id,
        command_type=EquipmentCommandType.START_SESSION,
        payload=payload,
        idempotency_key=idempotency_key,
        status=EquipmentCommandStatus.PENDING,
        available_at=now,
        expires_at=expires_at,
    )
    db.add(command)
    PaymentStateMachine.transition(
        payment,
        expected_status=PaymentStatus.AUTHORIZED,
        new_status=PaymentStatus.EQUIPMENT_START_PENDING,
        db=db,
    )
    add_audit(
        db,
        event_type="wash_session_created",
        entity_type="wash_session",
        entity_id=session.id,
        actor_user_id=payment.user_id,
        data={"payment_id": str(payment.id)},
    )
    add_audit(
        db,
        event_type="equipment_command_created",
        entity_type="equipment_command",
        entity_id=command.id,
        data={"wash_session_id": str(session.id), "station_id": str(payment.station_id)},
    )
    return session, command


def to_response(session: WashSession) -> WashSessionResponse:
    session.reconcile_balance()
    return WashSessionResponse(
        session_id=session.id,
        payment_id=session.payment_id,
        status=session.status.value,
        station=session.station,
        tariff_version_id=session.tariff_version_id,
        initial_credit_minor=session.initial_credit_minor,
        top_up_credit_minor=session.top_up_credit_minor,
        consumed_amount_minor=session.consumed_amount_minor,
        remaining_credit_minor=session.remaining_credit_minor,
        currency=session.payment.currency,
        active_program_id=session.active_program_id,
        started_at=session.started_at,
        finished_at=session.finished_at,
    )


def _visible_query(user: User) -> Select[tuple[WashSession]]:
    query = select(WashSession).options(
        selectinload(WashSession.station), selectinload(WashSession.payment)
    )
    if user.role not in {UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN}:
        if user.role in {UserRole.OWNER, UserRole.MANAGER, UserRole.SUPPORT}:
            query = query.join(PaymentTransaction).where(
                exists().where(
                    CompanyUser.company_id == PaymentTransaction.company_id,
                    CompanyUser.user_id == user.id,
                )
            )
        else:
            query = query.where(WashSession.user_id == user.id)
    return query


async def get_session(db: AsyncSession, *, session_id: UUID, user: User) -> WashSessionResponse:
    session = await db.scalar(_visible_query(user).where(WashSession.id == session_id))
    if session is None:
        raise ForbiddenError("wash_session_unavailable", "Wash session is unavailable")
    return to_response(session)


async def get_active_session(db: AsyncSession, *, user: User) -> WashSessionResponse:
    session = await db.scalar(
        _visible_query(user)
        .where(
            WashSession.status.in_(
                [
                    WashSessionStatus.START_PENDING,
                    WashSessionStatus.STARTED,
                    WashSessionStatus.ACTIVE,
                    WashSessionStatus.PAUSED,
                    WashSessionStatus.STOPPING,
                ]
            )
        )
        .order_by(WashSession.created_at.desc())
        .limit(1)
    )
    if session is None:
        raise ForbiddenError("active_wash_session_unavailable", "No active wash session")
    return to_response(session)
