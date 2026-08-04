from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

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
    active_program_id: UUID | None
    started_at: datetime | None
    finished_at: datetime | None
