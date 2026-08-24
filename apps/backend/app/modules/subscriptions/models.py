from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class SubscriptionPlanCode(StrEnum):
    FREE = "FREE"
    PLUS = "PLUS"
    MAX = "MAX"


class UserSubscriptionStatus(StrEnum):
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    SUPERSEDED = "SUPERSEDED"


class SubscriptionOrderStatus(StrEnum):
    PAYMENT_PENDING = "PAYMENT_PENDING"
    ACTIVE = "ACTIVE"
    FAILED = "FAILED"
    MANUAL_REVIEW = "MANUAL_REVIEW"


class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"
    __table_args__ = (
        CheckConstraint("price_minor >= 0", name="ck_subscription_plan_price_nonnegative"),
        CheckConstraint("duration_days > 0", name="ck_subscription_plan_duration_positive"),
        CheckConstraint("length(currency) = 3", name="ck_subscription_plan_currency_length"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[SubscriptionPlanCode] = mapped_column(
        Enum(SubscriptionPlanCode, name="subscription_plan_code"), unique=True, index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(255), default="")
    price_minor: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="BYN")
    duration_days: Mapped[int] = mapped_column(Integer, default=30)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    includes_all_washes: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    provider_account_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("payment_provider_accounts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    wash_links: Mapped[list["SubscriptionPlanCarWash"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )
    provider_account = relationship("PaymentProviderAccount")


class SubscriptionPlanCarWash(Base):
    __tablename__ = "subscription_plan_car_washes"
    __table_args__ = (
        UniqueConstraint("plan_id", "car_wash_id", name="uq_subscription_plan_car_wash"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    plan_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("subscription_plans.id", ondelete="CASCADE"), index=True
    )
    car_wash_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("car_washes.id", ondelete="CASCADE"), index=True
    )
    plan: Mapped[SubscriptionPlan] = relationship(back_populates="wash_links")
    car_wash = relationship("CarWash")


class SubscriptionOrder(Base):
    __tablename__ = "subscription_orders"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_subscription_order_idempotency"),
        CheckConstraint("amount_minor > 0", name="ck_subscription_order_amount_positive"),
        CheckConstraint("duration_days > 0", name="ck_subscription_order_duration_positive"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    plan_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("subscription_plans.id", ondelete="RESTRICT"), index=True
    )
    status: Mapped[SubscriptionOrderStatus] = mapped_column(
        Enum(SubscriptionOrderStatus, name="subscription_order_status"), index=True
    )
    amount_minor: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    duration_days: Mapped[int] = mapped_column(Integer)
    idempotency_key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    plan: Mapped[SubscriptionPlan] = relationship()


class UserSubscription(Base):
    __tablename__ = "user_subscriptions"
    __table_args__ = (UniqueConstraint("payment_id", name="uq_user_subscription_payment"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    plan_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("subscription_plans.id", ondelete="RESTRICT"), index=True
    )
    payment_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("payment_transactions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    status: Mapped[UserSubscriptionStatus] = mapped_column(
        Enum(UserSubscriptionStatus, name="user_subscription_status"), index=True
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    plan: Mapped[SubscriptionPlan] = relationship()
    payment = relationship("PaymentTransaction")
