import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.car_washes.schemas import CarWashResponse, StationResponse
from app.modules.payments.models import RefundReasonCode

IDEMPOTENCY_KEY_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$"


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


class RefundCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: RefundReasonCode
    reason_text: str | None = Field(default=None, max_length=255)

    @field_validator("reason_text")
    @classmethod
    def sanitize_reason_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if any(ord(character) < 32 for character in value):
            raise ValueError("reason_text contains control characters")
        sanitized = " ".join(value.split())
        if sanitized and re.search(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)", sanitized):
            raise ValueError("reason_text must not contain card credentials")
        if sanitized and re.search(
            r"\b(?:cvv2?|cvc2?|card security code)\s*[:#-]?\s*\d{3,4}\b",
            sanitized,
            re.IGNORECASE,
        ):
            raise ValueError("reason_text must not contain card credentials")
        return sanitized or None


class RefundResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    payment_id: UUID
    amount_minor: int
    currency: str
    reason_code: RefundReasonCode
    reason_text: str | None
    status: str
    requested_by_user_id: UUID | None
    approved_at: datetime | None
    cancelled_at: datetime | None
    created_at: datetime
    updated_at: datetime
