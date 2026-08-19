from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.integrations.equipment.base import EquipmentExecutionOutcome


class EquipmentCommandStatus(StrEnum):
    PENDING = "PENDING"
    DISPATCHED = "DISPATCHED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class EquipmentCommandType(StrEnum):
    START_SESSION = "START_SESSION"
    ADD_CREDIT = "ADD_CREDIT"
    STOP_SESSION = "STOP_SESSION"


class EquipmentCommand(Base):
    __tablename__ = "equipment_commands"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    wash_session_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("wash_sessions.id"), index=True
    )
    station_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("wash_stations.id"), index=True
    )
    gateway_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    command_type: Mapped[EquipmentCommandType] = mapped_column(
        Enum(EquipmentCommandType, name="equipment_command_type")
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    status: Mapped[EquipmentCommandStatus] = mapped_column(
        Enum(EquipmentCommandStatus, name="equipment_command_status"),
        default=EquipmentCommandStatus.PENDING,
        index=True,
    )
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    execution_outcome: Mapped[EquipmentExecutionOutcome | None] = mapped_column(
        Enum(EquipmentExecutionOutcome, name="equipment_execution_outcome"),
        nullable=True,
    )
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
