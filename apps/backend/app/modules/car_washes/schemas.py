from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TariffRateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    program_id: UUID
    program_code: str
    program_name: str
    price_minor_per_minute: int
    billing_interval_ms: int


class StationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    number: int
    name: str | None
    status: str
    active_tariff_version_id: UUID | None
    supports_add_credit: bool = False
    equipment_status: str = "UNKNOWN"
    equipment_config: dict[str, str | int | bool | None] = {}
    last_seen_at: datetime | None = None


class CarWashResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    company_id: UUID | None = None
    name: str
    city: str
    address: str
    latitude: float
    longitude: float
    is_open_24_7: bool
    minimum_price_minor: int | None
    distance_meters: int | None = None
    required_plan: str | None = None
    current_plan: str = "FREE"
    is_accessible: bool = False
    available_stations_count: int = 0
    stations_count: int = 0
    source: str = "allwashing"
    is_integrated: bool = True
    is_active: bool = True
    lifecycle_status: str = "ACTIVE"
    opening_hours: str | None = None
    phone: str | None = None
    website: str | None = None
    operator: str | None = None
    brand: str | None = None
    self_service: str | None = None


class CarWashDetailResponse(CarWashResponse):
    stations: list[StationResponse] = []
    programs: list[TariffRateResponse] = []


class CarWashMapResponse(BaseModel):
    items: list[CarWashResponse]
    count: int
    truncated: bool = False


class CompanyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=180)
    legal_name: str | None = Field(default=None, max_length=255)
    tax_id: str | None = Field(default=None, max_length=32)


class CompanyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    legal_name: str | None
    tax_id: str | None
    status: str


class CarWashCreate(BaseModel):
    company_id: UUID
    name: str = Field(min_length=2, max_length=160)
    city: str = Field(min_length=2, max_length=100)
    address: str = Field(min_length=3, max_length=255)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    is_open_24_7: bool = False
    minimum_price_minor: int = Field(default=500, ge=1, le=1_000_000)
    opening_hours: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    website: str | None = Field(default=None, max_length=500)


class StationCreate(BaseModel):
    number: int = Field(ge=1, le=999)
    name: str | None = Field(default=None, max_length=120)
    controller_station_id: str | None = Field(default=None, max_length=120)
    supports_add_credit: bool = False
    equipment_status: str = "UNKNOWN"
    equipment_config: dict[str, str | int | bool | None] = {}
    last_seen_at: datetime | None = None


class CarWashUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    city: str | None = Field(default=None, min_length=2, max_length=100)
    address: str | None = Field(default=None, min_length=3, max_length=255)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    is_open_24_7: bool | None = None
    opening_hours: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=64)
    website: str | None = Field(default=None, max_length=500)
    minimum_price_minor: int | None = Field(default=None, ge=1, le=1_000_000)


class StationUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    status: str | None = Field(
        default=None, pattern=r"^(AVAILABLE|RESERVED|BUSY|OFFLINE|DISABLED)$"
    )
    controller_station_id: str | None = Field(default=None, max_length=120)
    supports_add_credit: bool | None = None


class EquipmentUpdate(BaseModel):
    status: str = Field(pattern=r"^(UNKNOWN|ONLINE|OFFLINE|FAULT|MAINTENANCE)$")
    config: dict[str, str | int | bool | None] = Field(default_factory=dict, max_length=50)


class ModerationSubmit(BaseModel):
    company_id: UUID | None = None
    note: str | None = Field(default=None, max_length=1000)


class ModerationReview(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class ModerationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    car_wash_id: UUID
    company_id: UUID
    request_type: str
    status: str
    note: str | None
    review_note: str | None
    created_at: datetime
    reviewed_at: datetime | None


class ProgramRateInput(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9_]{2,48}$")
    name: str = Field(min_length=2, max_length=120)
    price_minor_per_minute: int = Field(ge=0, le=1_000_000)
    controller_program_id: str | None = Field(default=None, max_length=120)


class TariffVersionCreate(BaseModel):
    name: str = Field(default="Основной тариф", min_length=2, max_length=120)
    rates: list[ProgramRateInput] = Field(min_length=1, max_length=50)


class TariffVersionResponse(BaseModel):
    id: UUID
    version: int
    status: str
    effective_from: datetime | None
    rates: list[TariffRateResponse]


class QrResolveResponse(BaseModel):
    qr_version: int
    car_wash: CarWashResponse
    station: StationResponse
    tariff: TariffVersionResponse | None
    allowed_top_up_amounts_minor: list[int]


class OwnerCarWashOverview(BaseModel):
    car_wash: CarWashResponse
    stations: list[StationResponse]
    tariff: TariffVersionResponse | None


class OwnerDashboardResponse(BaseModel):
    car_washes_count: int
    stations_count: int
    available_stations_count: int
    gmv_minor: int
    errors_count: int
