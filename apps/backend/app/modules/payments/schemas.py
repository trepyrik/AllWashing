from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.car_washes.schemas import CarWashResponse, StationResponse


class PaymentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reservation_id: UUID
    amount_minor: int = Field(ge=1, le=1_000_000)
    bonus_amount_minor: int = Field(default=0, ge=0, le=1_000_000)
    payment_method: str = Field(min_length=1, max_length=40)
    save_card: bool = False


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    payment_id: UUID
    status: str
    amount_minor: int
    bonus_amount_minor: int
    card_amount_minor: int
    currency: str
    checkout_url: str | None
    expires_at: datetime | None
    station: StationResponse | None = None
    car_wash: CarWashResponse | None = None
    failure_reason: str | None = None
    support_reference_id: UUID | None = None
