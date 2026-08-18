from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class PaymentProviderAccountMode(StrEnum):
    SANDBOX = "SANDBOX"
    PRODUCTION = "PRODUCTION"


class PaymentProviderAccountStatus(StrEnum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    DISABLED = "DISABLED"


class PaymentProviderAccount(Base):
    __tablename__ = "payment_provider_accounts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["company_id", "car_wash_id"],
            ["car_washes.company_id", "car_washes.id"],
            name="fk_payment_account_car_wash_company",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "provider",
            "provider_mode",
            "external_merchant_id",
            name="uq_payment_account_external_merchant",
        ),
        CheckConstraint(
            "NOT is_default OR car_wash_id IS NULL",
            name="ck_payment_account_default_company_scope",
        ),
        Index(
            "uq_payment_account_active_wash_route",
            "car_wash_id",
            "provider",
            "provider_mode",
            unique=True,
            postgresql_where=text("status = 'ACTIVE' AND car_wash_id IS NOT NULL"),
        ),
        Index(
            "uq_payment_account_active_company_default",
            "company_id",
            "provider",
            "provider_mode",
            unique=True,
            postgresql_where=text("status = 'ACTIVE' AND is_default AND car_wash_id IS NULL"),
        ),
        Index(
            "ix_payment_account_routing",
            "company_id",
            "provider",
            "provider_mode",
            "status",
            "car_wash_id",
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    company_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    car_wash_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    provider: Mapped[str] = mapped_column(String(32))
    provider_mode: Mapped[PaymentProviderAccountMode] = mapped_column(
        Enum(PaymentProviderAccountMode, name="payment_provider_account_mode")
    )
    external_merchant_id: Mapped[str] = mapped_column(String(160))
    credential_reference: Mapped[str] = mapped_column(String(255))
    status: Mapped[PaymentProviderAccountStatus] = mapped_column(
        Enum(PaymentProviderAccountStatus, name="payment_provider_account_status"),
        default=PaymentProviderAccountStatus.PENDING,
        index=True,
    )
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    company = relationship("Company")
    car_wash = relationship(
        "CarWash",
        foreign_keys=[company_id, car_wash_id],
        overlaps="company",
    )
