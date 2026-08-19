from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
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


class WashSessionTopUpStatus(StrEnum):
    CREATED = "CREATED"
    PAYMENT_PENDING = "PAYMENT_PENDING"
    CUSTOMER_ACTION_REQUIRED = "CUSTOMER_ACTION_REQUIRED"
    AUTHORIZED = "AUTHORIZED"
    CREDIT_PENDING = "CREDIT_PENDING"
    CREDIT_APPLIED = "CREDIT_APPLIED"
    CAPTURE_PENDING = "CAPTURE_PENDING"
    SETTLED = "SETTLED"
    CANCEL_PENDING = "CANCEL_PENDING"
    CANCELLED = "CANCELLED"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    FAILED = "FAILED"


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
    payment = relationship("PaymentTransaction", foreign_keys="WashSession.payment_id")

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


class WashSessionTopUp(Base):
    __tablename__ = "wash_session_top_ups"
    __table_args__ = (
        UniqueConstraint("payment_id", name="uq_wash_session_top_up_payment"),
        UniqueConstraint(
            "wash_session_id", "idempotency_key", name="uq_top_up_session_idempotency"
        ),
        UniqueConstraint("equipment_command_id", name="uq_top_up_equipment_command"),
        CheckConstraint("amount_minor > 0", name="ck_top_up_amount_positive"),
        CheckConstraint("length(currency) = 3", name="ck_top_up_currency_length"),
        Index(
            "uq_wash_session_one_active_top_up",
            "wash_session_id",
            unique=True,
            postgresql_where=text(
                "status IN ('CREATED', 'PAYMENT_PENDING', 'CUSTOMER_ACTION_REQUIRED', "
                "'AUTHORIZED', 'CREDIT_PENDING', 'CREDIT_APPLIED', 'CAPTURE_PENDING', "
                "'CANCEL_PENDING', 'MANUAL_REVIEW')"
            ),
            sqlite_where=text(
                "status IN ('CREATED', 'PAYMENT_PENDING', 'CUSTOMER_ACTION_REQUIRED', "
                "'AUTHORIZED', 'CREDIT_PENDING', 'CREDIT_APPLIED', 'CAPTURE_PENDING', "
                "'CANCEL_PENDING', 'MANUAL_REVIEW')"
            ),
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    wash_session_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("wash_sessions.id", ondelete="RESTRICT"), index=True
    )
    payment_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payment_transactions.id", ondelete="RESTRICT"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    station_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("wash_stations.id", ondelete="RESTRICT"), index=True
    )
    amount_minor: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="BYN")
    status: Mapped[WashSessionTopUpStatus] = mapped_column(
        Enum(WashSessionTopUpStatus, name="wash_session_top_up_status"),
        default=WashSessionTopUpStatus.CREATED,
        index=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    equipment_command_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("equipment_commands.id", use_alter=True, ondelete="RESTRICT"),
        nullable=True,
    )
    authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    credit_applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
