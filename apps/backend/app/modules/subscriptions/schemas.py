from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class SubscriptionPlanResponse(BaseModel):
    id: UUID
    code: str
    name: str
    description: str
    price_minor: int
    currency: str
    duration_days: int
    is_active: bool
    includes_all_washes: bool
    sort_order: int
    is_current: bool
    is_purchasable: bool
    included_wash_count: int
    provider_account_id: UUID | None


class CurrentSubscriptionResponse(BaseModel):
    plan_id: UUID
    code: str
    name: str
    starts_at: datetime | None
    expires_at: datetime | None
    is_fallback: bool


class SubscriptionPurchaseCreate(BaseModel):
    plan_id: UUID


class SubscriptionPurchaseResponse(BaseModel):
    order_id: UUID
    payment_id: UUID
    plan_id: UUID
    status: str
    payment_status: str
    amount_minor: int
    currency: str
    checkout_url: str | None
    expires_at: datetime | None


class SubscriptionPlanUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=255)
    price_minor: int | None = Field(default=None, ge=0, le=10_000_000)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    duration_days: int | None = Field(default=None, ge=1, le=3660)
    is_active: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=1000)
    provider_account_id: UUID | None = None


class SubscriptionPlanAssignmentUpdate(BaseModel):
    car_wash_ids: list[UUID] = Field(max_length=10_000)
