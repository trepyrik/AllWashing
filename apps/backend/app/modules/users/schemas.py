from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.users.models import UserRole


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    phone: str
    phone_verified_at: datetime | None
    email: str | None
    email_verified_at: datetime | None
    username: str | None
    first_name: str | None
    last_name: str | None
    role: UserRole
    is_active: bool


class ProfileUpdateRequest(BaseModel):
    first_name: str | None = Field(default=None, max_length=80)
    last_name: str | None = Field(default=None, max_length=80)


class ChangeEmailRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class ChangeEmailVerifyRequest(BaseModel):
    challenge_id: str = Field(min_length=32, max_length=128)
    code: str = Field(pattern=r"^\d{6}$")


class ChangePhoneRequest(BaseModel):
    phone: str = Field(min_length=7, max_length=32)


class ChangePhoneVerifyRequest(BaseModel):
    challenge_id: str = Field(min_length=32, max_length=128)
    code: str = Field(pattern=r"^\d{6}$")


class ChallengeAcceptedResponse(BaseModel):
    status: str = "accepted"
    challenge_id: str
    expires_in_seconds: int
