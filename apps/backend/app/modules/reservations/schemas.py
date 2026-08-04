from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.modules.car_washes.schemas import StationResponse, TariffVersionResponse


class ReservationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reservation_id: UUID
    station_id: UUID
    tariff_version_id: UUID
    status: str
    expires_at: datetime
    allowed_payment_amounts_minor: list[int]
    station: StationResponse
    tariff: TariffVersionResponse
