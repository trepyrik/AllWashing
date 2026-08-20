from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.modules.users.models import UserRole


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    phone: str
    username: str | None
    role: UserRole
    is_active: bool
