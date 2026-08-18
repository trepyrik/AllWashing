import re
from datetime import datetime
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.payment_accounts.models import (
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)


def validate_credential_reference(value: str) -> str:
    normalized = value.strip()
    if (
        len(normalized) > 255
        or re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)+",
            normalized,
        )
        is None
    ):
        raise ValueError("credential_reference must be an opaque secret-store identifier")
    return normalized


class PaymentProviderAccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: UUID
    car_wash_id: UUID | None = None
    provider: str = Field(min_length=1, max_length=32)
    provider_mode: PaymentProviderAccountMode
    external_merchant_id: str = Field(min_length=1, max_length=160)
    credential_reference: str

    @field_validator("provider")
    @classmethod
    def normalize_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("provider is required")
        return normalized

    @field_validator("external_merchant_id")
    @classmethod
    def normalize_external_merchant_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("external_merchant_id is required")
        return normalized

    @field_validator("credential_reference")
    @classmethod
    def check_credential_reference(cls, value: str) -> str:
        return validate_credential_reference(value)


class PaymentProviderAccountPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credential_reference: str | None = None

    @field_validator("credential_reference")
    @classmethod
    def check_credential_reference(cls, value: str | None) -> str | None:
        return validate_credential_reference(value) if value is not None else None

    @model_validator(mode="after")
    def require_explicit_change(self) -> Self:
        if self.credential_reference is None:
            raise ValueError("credential_reference is required")
        return self


class PaymentProviderAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_id: UUID
    car_wash_id: UUID | None
    provider: str
    provider_mode: PaymentProviderAccountMode
    external_merchant_id: str
    credential_reference: str
    status: PaymentProviderAccountStatus
    is_default: bool
    created_at: datetime
    updated_at: datetime
    activated_at: datetime | None
    suspended_at: datetime | None
    disabled_at: datetime | None


class OwnerPaymentAccountStatus(BaseModel):
    configured: bool
    provider: str | None = None
    mode: PaymentProviderAccountMode | None = None
    status: PaymentProviderAccountStatus | None = None
    car_wash_specific: bool = False
