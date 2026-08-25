from uuid import UUID

from pydantic import BaseModel, ConfigDict


class PaymentMethodCapabilityResponse(BaseModel):
    status: str
    provider: str
    hosted_checkout_fallback: bool = True


class SavedPaymentMethodResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    provider: str
    brand: str
    last4: str
    is_default: bool
    status: str


class CardLinkResponse(BaseModel):
    status: str
    checkout_url: str | None = None
