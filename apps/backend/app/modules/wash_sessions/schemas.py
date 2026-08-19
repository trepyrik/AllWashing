from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.car_washes.schemas import StationResponse


class WashSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    session_id: UUID
    payment_id: UUID
    status: str
    station: StationResponse
    tariff_version_id: UUID
    initial_credit_minor: int
    top_up_credit_minor: int
    consumed_amount_minor: int
    remaining_credit_minor: int
    currency: str
    active_program_id: UUID | None
    started_at: datetime | None
    finished_at: datetime | None


class TopUpOptionsResponse(BaseModel):
    currency: str
    amounts_minor: list[int]


class WashSessionTopUpCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_minor: int = Field(ge=1, le=1_000_000)


class WashSessionTopUpResponse(BaseModel):
    id: UUID
    payment_id: UUID
    status: str
    amount_minor: int
    currency: str
    checkout_url: str | None = None
    expires_at: datetime | None = None
