from uuid import UUID

from pydantic import BaseModel, ConfigDict


class CarWashResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    city: str
    address: str
    latitude: float
    longitude: float
    is_open_24_7: bool
    minimum_price_minor: int
    distance_meters: int | None = None
