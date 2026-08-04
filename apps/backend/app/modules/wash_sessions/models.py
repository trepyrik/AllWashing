from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class WashSessionStatus(StrEnum):
    CREATED = "CREATED"
    START_PENDING = "START_PENDING"
    STARTED = "STARTED"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    STOPPING = "STOPPING"
    COMPLETED = "COMPLETED"
    START_FAILED = "START_FAILED"
    CANCELLED = "CANCELLED"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"


class WashSession(Base):
    __tablename__ = "wash_sessions"
    __table_args__ = (
        UniqueConstraint("payment_id", name="uq_wash_session_payment"),
        CheckConstraint("initial_credit_minor >= 0", name="ck_session_initial_nonnegative"),
        CheckConstraint("top_up_credit_minor >= 0", name="ck_session_topup_nonnegative"),
        CheckConstraint("consumed_amount_minor >= 0", name="ck_session_consumed_nonnegative"),
        CheckConstraint("remaining_credit_minor >= 0", name="ck_session_remaining_nonnegative"),
        CheckConstraint(
            "initial_credit_minor + top_up_credit_minor - consumed_amount_minor "
            "= remaining_credit_minor",
            name="ck_session_credit_invariant",
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payment_transactions.id"), unique=True
    )
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"), index=True)
    station_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("wash_stations.id"), index=True
    )
    tariff_version_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tariff_versions.id")
    )
    status: Mapped[WashSessionStatus] = mapped_column(
        Enum(WashSessionStatus, name="wash_session_status"),
        default=WashSessionStatus.CREATED,
        index=True,
    )
    initial_credit_minor: Mapped[int] = mapped_column(Integer)
    top_up_credit_minor: Mapped[int] = mapped_column(Integer, default=0)
    consumed_amount_minor: Mapped[int] = mapped_column(Integer, default=0)
    remaining_credit_minor: Mapped[int] = mapped_column(Integer)
    active_program_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("wash_programs.id"), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    station = relationship("WashStation")
    payment = relationship("PaymentTransaction")

    def credit_is_consistent(self) -> bool:
        return (
            self.initial_credit_minor + self.top_up_credit_minor - self.consumed_amount_minor
            == self.remaining_credit_minor
        )

    def reconcile_balance(self) -> bool:
        if self.credit_is_consistent():
            return True
        self.status = WashSessionStatus.RECONCILIATION_REQUIRED
        return False
