import secrets
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CompanyStatus(StrEnum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"


class StationStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    RESERVED = "RESERVED"
    BUSY = "BUSY"
    OFFLINE = "OFFLINE"
    DISABLED = "DISABLED"


class TariffVersionStatus(StrEnum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"


class WashLifecycleStatus(StrEnum):
    DRAFT = "DRAFT"
    PENDING_REVIEW = "PENDING_REVIEW"
    ACTIVE = "ACTIVE"
    REJECTED = "REJECTED"


class ModerationRequestStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(180))
    legal_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    tax_id: Mapped[str | None] = mapped_column(String(32), nullable=True, unique=True)
    status: Mapped[CompanyStatus] = mapped_column(
        Enum(CompanyStatus, name="company_status"), default=CompanyStatus.PENDING
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    car_washes: Mapped[list["CarWash"]] = relationship(back_populates="company")


class CompanyUser(Base):
    __tablename__ = "company_users"
    __table_args__ = (UniqueConstraint("company_id", "user_id", name="uq_company_user"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    company_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(32), default="OWNER")


class CarWash(Base):
    __tablename__ = "car_washes"
    __table_args__ = (
        UniqueConstraint("company_id", "id", name="uq_car_wash_company_id"),
        UniqueConstraint(
            "external_source",
            "external_type",
            "external_id",
            name="uq_car_wash_external_identity",
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    company_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(160))
    city: Mapped[str] = mapped_column(String(100), index=True)
    address: Mapped[str] = mapped_column(String(255))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_integrated: Mapped[bool] = mapped_column(Boolean, default=True)
    lifecycle_status: Mapped[WashLifecycleStatus] = mapped_column(
        String(24), default=WashLifecycleStatus.ACTIVE, index=True
    )
    is_open_24_7: Mapped[bool] = mapped_column(Boolean, default=False)
    minimum_price_minor: Mapped[int | None] = mapped_column(Integer, nullable=True, default=500)
    external_source: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    external_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    opening_hours: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    operator: Mapped[str | None] = mapped_column(String(160), nullable=True)
    brand: Mapped[str | None] = mapped_column(String(160), nullable=True)
    self_service: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    company: Mapped[Company | None] = relationship(back_populates="car_washes")
    moderation_requests: Mapped[list["WashModerationRequest"]] = relationship(
        back_populates="car_wash", cascade="all, delete-orphan"
    )
    stations: Mapped[list["WashStation"]] = relationship(
        back_populates="car_wash", cascade="all, delete-orphan"
    )
    tariff_plans: Mapped[list["TariffPlan"]] = relationship(
        back_populates="car_wash", cascade="all, delete-orphan"
    )


class WashStation(Base):
    __tablename__ = "wash_stations"
    __table_args__ = (UniqueConstraint("car_wash_id", "number", name="uq_station_number_per_wash"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    car_wash_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("car_washes.id", ondelete="CASCADE"), index=True
    )
    number: Mapped[int] = mapped_column(Integer)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[StationStatus] = mapped_column(
        Enum(StationStatus, name="station_status"), default=StationStatus.AVAILABLE
    )
    controller_station_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    supports_add_credit: Mapped[bool] = mapped_column(Boolean, default=False)
    equipment_status: Mapped[str] = mapped_column(String(24), default="UNKNOWN", index=True)
    equipment_config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    active_tariff_version_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tariff_versions.id", ondelete="SET NULL"), nullable=True
    )
    car_wash: Mapped[CarWash] = relationship(back_populates="stations")
    qr_codes: Mapped[list["StationQrCode"]] = relationship(
        back_populates="station", cascade="all, delete-orphan"
    )


class WashProgram(Base):
    __tablename__ = "wash_programs"
    __table_args__ = (UniqueConstraint("car_wash_id", "code", name="uq_program_code_per_wash"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    car_wash_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("car_washes.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(48))
    name: Mapped[str] = mapped_column(String(120))
    controller_program_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class TariffPlan(Base):
    __tablename__ = "tariff_plans"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    car_wash_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("car_washes.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    car_wash: Mapped[CarWash] = relationship(back_populates="tariff_plans")
    versions: Mapped[list["TariffVersion"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )


class TariffVersion(Base):
    __tablename__ = "tariff_versions"
    __table_args__ = (UniqueConstraint("tariff_plan_id", "version", name="uq_tariff_plan_version"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    tariff_plan_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tariff_plans.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[TariffVersionStatus] = mapped_column(
        Enum(TariffVersionStatus, name="tariff_version_status"), default=TariffVersionStatus.DRAFT
    )
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    plan: Mapped[TariffPlan] = relationship(back_populates="versions")
    rates: Mapped[list["TariffRate"]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )


class TariffRate(Base):
    __tablename__ = "tariff_rates"
    __table_args__ = (
        UniqueConstraint("tariff_version_id", "program_id", name="uq_tariff_rate_program"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    tariff_version_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tariff_versions.id", ondelete="CASCADE"), index=True
    )
    program_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("wash_programs.id", ondelete="CASCADE"), index=True
    )
    price_minor_per_minute: Mapped[int] = mapped_column(Integer)
    billing_interval_ms: Mapped[int] = mapped_column(Integer, default=1000)
    minimum_charge_minor: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[TariffVersion] = relationship(back_populates="rates")
    program: Mapped[WashProgram] = relationship()


class StationQrCode(Base):
    __tablename__ = "station_qr_codes"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    station_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("wash_stations.id", ondelete="CASCADE"), index=True
    )
    public_token: Mapped[str] = mapped_column(
        String(96), unique=True, index=True, default=lambda: secrets.token_urlsafe(32)
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    station: Mapped[WashStation] = relationship(back_populates="qr_codes")


class CatalogSyncRun(Base):
    __tablename__ = "catalog_sync_runs"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    source: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(24))
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_count: Mapped[int] = mapped_column(Integer, default=0)
    valid_count: Mapped[int] = mapped_column(Integer, default=0)
    created_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, default=0)
    unchanged_count: Mapped[int] = mapped_column(Integer, default=0)
    invalid_count: Mapped[int] = mapped_column(Integer, default=0)
    possible_duplicates: Mapped[int] = mapped_column(Integer, default=0)
    integrated_linked: Mapped[int] = mapped_column(Integer, default=0)
    catalog_only_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)


class WashModerationRequest(Base):
    __tablename__ = "wash_moderation_requests"
    __table_args__ = (
        Index(
            "uq_wash_moderation_request_pending",
            "car_wash_id",
            "request_type",
            unique=True,
            postgresql_where=text("status = 'PENDING'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    car_wash_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("car_washes.id", ondelete="CASCADE"), index=True
    )
    company_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    submitted_by_user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    request_type: Mapped[str] = mapped_column(String(24), index=True)
    status: Mapped[ModerationRequestStatus] = mapped_column(
        String(24), default=ModerationRequestStatus.PENDING, index=True
    )
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    reviewed_by_user_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    review_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), index=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    car_wash: Mapped[CarWash] = relationship(back_populates="moderation_requests")
