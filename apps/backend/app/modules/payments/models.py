from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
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
    event,
    inspect,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class PaymentStatus(StrEnum):
    CREATED = "CREATED"
    CHECKOUT_PENDING = "CHECKOUT_PENDING"
    CUSTOMER_ACTION_REQUIRED = "CUSTOMER_ACTION_REQUIRED"
    AUTHORIZATION_PENDING = "AUTHORIZATION_PENDING"
    AUTHORIZED = "AUTHORIZED"
    EQUIPMENT_START_PENDING = "EQUIPMENT_START_PENDING"
    EQUIPMENT_STARTED = "EQUIPMENT_STARTED"
    CAPTURE_PENDING = "CAPTURE_PENDING"
    PAID = "PAID"
    CANCEL_PENDING = "CANCEL_PENDING"
    CANCELLED = "CANCELLED"
    REFUND_PENDING = "REFUND_PENDING"
    PARTIALLY_REFUNDED = "PARTIALLY_REFUNDED"
    REFUNDED = "REFUNDED"
    FAILED = "FAILED"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class PaymentPurpose(StrEnum):
    WASH_START = "WASH_START"
    SESSION_TOP_UP = "SESSION_TOP_UP"
    SUBSCRIPTION_PURCHASE = "SUBSCRIPTION_PURCHASE"


class PaymentTransaction(Base):
    __tablename__ = "payment_transactions"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_payment_user_idempotency"),
        UniqueConstraint("reservation_id", name="uq_payment_reservation"),
        CheckConstraint("amount_minor >= 0", name="ck_payment_amount_nonnegative"),
        CheckConstraint("bonus_amount_minor >= 0", name="ck_payment_bonus_nonnegative"),
        CheckConstraint("card_amount_minor >= 0", name="ck_payment_card_nonnegative"),
        CheckConstraint(
            "amount_minor = bonus_amount_minor + card_amount_minor",
            name="ck_payment_amount_components",
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"), index=True)
    company_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id"), index=True
    )
    car_wash_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("car_washes.id"), index=True, nullable=True
    )
    station_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("wash_stations.id"), index=True, nullable=True
    )
    reservation_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("station_reservations.id"), unique=True, nullable=True
    )
    wash_session_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("wash_sessions.id", use_alter=True),
        nullable=True,
        index=True,
    )
    subscription_order_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("subscription_orders.id", ondelete="RESTRICT"),
        nullable=True,
        unique=True,
        index=True,
    )
    purpose: Mapped[PaymentPurpose] = mapped_column(
        Enum(PaymentPurpose, name="payment_purpose"), default=PaymentPurpose.WASH_START, index=True
    )
    tariff_version_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tariff_versions.id"), nullable=True
    )
    provider: Mapped[str] = mapped_column(String(32))
    provider_account_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("payment_provider_accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    provider_merchant_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    provider_payment_id: Mapped[str | None] = mapped_column(String(160), unique=True, index=True)
    provider_transaction_id: Mapped[str | None] = mapped_column(
        String(160), unique=True, index=True, nullable=True
    )
    amount_minor: Mapped[int] = mapped_column(Integer)
    bonus_amount_minor: Mapped[int] = mapped_column(Integer, default=0)
    card_amount_minor: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="BYN")
    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus, name="payment_status"), default=PaymentStatus.CREATED, index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    payment_method: Mapped[str] = mapped_column(String(40))
    save_card: Mapped[bool] = mapped_column(default=False)
    checkout_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    checkout_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failure_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    failure_message: Mapped[str | None] = mapped_column(String(255), nullable=True)
    authorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    station = relationship("WashStation")
    car_wash = relationship("CarWash")
    provider_account = relationship("PaymentProviderAccount")


@event.listens_for(PaymentTransaction, "before_update")
def prevent_provider_account_rebinding(
    _mapper: object, _connection: object, target: PaymentTransaction
) -> None:
    if inspect(target).attrs.provider_account_id.history.has_changes():
        raise ValueError("Payment provider account binding is immutable")


@event.listens_for(PaymentTransaction, "before_update")
def prevent_provider_transaction_rebinding(
    _mapper: object, _connection: object, target: PaymentTransaction
) -> None:
    history = inspect(target).attrs.provider_transaction_id.history
    if history.has_changes() and any(value is not None for value in history.deleted):
        raise ValueError("Payment provider transaction binding is immutable")


class PaymentProviderOperationType(StrEnum):
    CAPTURE = "CAPTURE"
    VOID = "VOID"
    REFUND = "REFUND"


class PaymentProviderOperationStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    CANCELLED = "CANCELLED"


class PaymentReconciliationStatus(StrEnum):
    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    RESOLVED = "RESOLVED"
    EXHAUSTED = "EXHAUSTED"


class PaymentProviderOperation(Base):
    __tablename__ = "payment_provider_operations"
    __table_args__ = (
        UniqueConstraint(
            "payment_id",
            "operation_type",
            name="uq_payment_provider_operation_payment_type",
        ),
        UniqueConstraint("request_id", name="uq_payment_provider_operation_request_id"),
        UniqueConstraint("refund_id", name="uq_payment_provider_operation_refund_id"),
        CheckConstraint("amount_minor > 0", name="ck_payment_provider_operation_amount_positive"),
        Index(
            "uq_payment_provider_operation_financial_direction",
            "payment_id",
            unique=True,
            postgresql_where=text("operation_type IN ('CAPTURE', 'VOID')"),
            sqlite_where=text("operation_type IN ('CAPTURE', 'VOID')"),
        ),
        Index(
            "ix_payment_provider_operation_schedule",
            "status",
            "available_at",
            "lease_expires_at",
        ),
        Index(
            "uq_payment_provider_operations_provider_tracking_id",
            "provider_tracking_id",
            unique=True,
        ),
        Index(
            "ix_payment_provider_operation_reconciliation_schedule",
            "reconciliation_status",
            "next_reconciliation_at",
            "reconciliation_lease_expires_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("payment_transactions.id", ondelete="CASCADE"),
        index=True,
    )
    provider_account_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("payment_provider_accounts.id", ondelete="RESTRICT"),
        index=True,
    )
    refund_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("refunds.id", ondelete="RESTRICT"),
        nullable=True,
    )
    operation_type: Mapped[PaymentProviderOperationType] = mapped_column(
        Enum(PaymentProviderOperationType, name="payment_provider_operation_type")
    )
    request_id: Mapped[str] = mapped_column(String(36))
    parent_provider_transaction_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    provider_tracking_id: Mapped[str] = mapped_column(String(160))
    amount_minor: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[PaymentProviderOperationStatus] = mapped_column(
        Enum(PaymentProviderOperationStatus, name="payment_provider_operation_status"),
        default=PaymentProviderOperationStatus.PENDING,
        index=True,
    )
    provider_operation_id: Mapped[str | None] = mapped_column(
        String(160), nullable=True, unique=True
    )
    provider_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    available_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=True, index=True
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    unknown_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    claim_token: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reconciliation_status: Mapped[PaymentReconciliationStatus] = mapped_column(
        Enum(PaymentReconciliationStatus, name="payment_reconciliation_status"),
        default=PaymentReconciliationStatus.NOT_REQUIRED,
        index=True,
    )
    reconciliation_attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    next_reconciliation_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    reconciliation_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reconciliation_lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    last_reconciled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    reconciliation_error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    reconciliation_claim_token: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    payment = relationship("PaymentTransaction")
    provider_account = relationship("PaymentProviderAccount")
    refund = relationship("Refund", foreign_keys=[refund_id], back_populates="provider_operation")


@event.listens_for(PaymentProviderOperation, "before_update")
def prevent_provider_operation_rebinding(
    _mapper: object, _connection: object, target: PaymentProviderOperation
) -> None:
    state = inspect(target)
    for field in (
        "payment_id",
        "provider_account_id",
        "refund_id",
        "operation_type",
        "request_id",
        "parent_provider_transaction_id",
        "provider_tracking_id",
        "amount_minor",
        "currency",
    ):
        if state.attrs[field].history.has_changes():
            raise ValueError("Provider operation financial binding is immutable")
    provider_id_history = state.attrs.provider_operation_id.history
    if provider_id_history.has_changes() and any(
        value is not None for value in provider_id_history.deleted
    ):
        raise ValueError("Provider operation binding is immutable")


class RefundStatus(StrEnum):
    REQUESTED = "REQUESTED"
    APPROVED = "APPROVED"
    PROVIDER_PENDING = "PROVIDER_PENDING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    CANCELLED = "CANCELLED"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class RefundReasonCode(StrEnum):
    CUSTOMER_REQUEST = "CUSTOMER_REQUEST"
    SERVICE_NOT_DELIVERED = "SERVICE_NOT_DELIVERED"
    SERVICE_QUALITY = "SERVICE_QUALITY"
    DUPLICATE_CHARGE = "DUPLICATE_CHARGE"
    OPERATOR_CORRECTION = "OPERATOR_CORRECTION"
    OTHER = "OTHER"


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_refund_amount_positive"),
        CheckConstraint("length(currency) = 3", name="ck_refund_currency_length"),
        Index(
            "uq_refund_active_full_workflow",
            "payment_id",
            unique=True,
            postgresql_where=text(
                "status IN ('REQUESTED', 'APPROVED', 'PROVIDER_PENDING', 'UNKNOWN', "
                "'MANUAL_REVIEW')"
            ),
            sqlite_where=text(
                "status IN ('REQUESTED', 'APPROVED', 'PROVIDER_PENDING', 'UNKNOWN', "
                "'MANUAL_REVIEW')"
            ),
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    payment_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("payment_transactions.id", ondelete="RESTRICT"),
        index=True,
    )
    capture_operation_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("payment_provider_operations.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    provider_account_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("payment_provider_accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    requested_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    amount_minor: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    reason_code: Mapped[RefundReasonCode] = mapped_column(
        Enum(RefundReasonCode, name="refund_reason_code")
    )
    reason_text: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[RefundStatus] = mapped_column(Enum(RefundStatus, name="refund_status"))
    provider_refund_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    payment = relationship("PaymentTransaction")
    capture_operation = relationship(
        "PaymentProviderOperation", foreign_keys=[capture_operation_id]
    )
    provider_account = relationship("PaymentProviderAccount")
    requested_by = relationship("User")
    provider_operation = relationship(
        "PaymentProviderOperation",
        foreign_keys="PaymentProviderOperation.refund_id",
        back_populates="refund",
        uselist=False,
    )


@event.listens_for(Refund, "before_update")
def prevent_refund_financial_rebinding(
    _mapper: object, _connection: object, target: Refund
) -> None:
    state = inspect(target)
    for field in (
        "payment_id",
        "capture_operation_id",
        "provider_account_id",
        "amount_minor",
        "currency",
        "provider_refund_id",
    ):
        history = state.attrs[field].history
        if history.has_changes() and (
            field != "provider_refund_id" or any(value is not None for value in history.deleted)
        ):
            raise ValueError("Refund financial binding is immutable")


class PaymentEventProcessingStatus(StrEnum):
    RECEIVED = "RECEIVED"
    PROCESSED = "PROCESSED"
    REJECTED = "REJECTED"


class PaymentEvent(Base):
    __tablename__ = "payment_events"
    __table_args__ = (
        UniqueConstraint("provider", "provider_event_id", name="uq_payment_event_provider_event"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    payment_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payment_transactions.id"), nullable=True, index=True
    )
    provider: Mapped[str] = mapped_column(String(32))
    provider_event_id: Mapped[str] = mapped_column(String(160))
    provider_payment_id: Mapped[str] = mapped_column(String(160), index=True)
    event_type: Mapped[str] = mapped_column(String(80))
    signature_valid: Mapped[bool] = mapped_column(default=False)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    processing_status: Mapped[PaymentEventProcessingStatus] = mapped_column(
        Enum(PaymentEventProcessingStatus, name="payment_event_processing_status"),
        default=PaymentEventProcessingStatus.RECEIVED,
        index=True,
    )
    processing_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
