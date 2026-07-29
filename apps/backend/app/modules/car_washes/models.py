from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CarWash(Base):
    __tablename__ = "car_washes"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(160))
    city: Mapped[str] = mapped_column(String(100), index=True)
    address: Mapped[str] = mapped_column(String(255))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_open_24_7: Mapped[bool] = mapped_column(Boolean, default=False)
    minimum_price_minor: Mapped[int] = mapped_column(Integer, default=500)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    stations: Mapped[list["WashStation"]] = relationship(back_populates="car_wash")


class WashStation(Base):
    __tablename__ = "wash_stations"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    car_wash_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("car_washes.id", ondelete="CASCADE"), index=True
    )
    number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="AVAILABLE")
    controller_station_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    car_wash: Mapped[CarWash] = relationship(back_populates="stations")
