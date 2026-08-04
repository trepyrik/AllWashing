from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import AuditLog


def add_audit(
    db: AsyncSession,
    *,
    event_type: str,
    entity_type: str,
    entity_id: UUID,
    actor_user_id: UUID | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditLog(
            event_type=event_type,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_user_id=actor_user_id,
            data=data or {},
        )
    )
