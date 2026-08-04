from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.modules.users.models import User
from app.modules.wash_sessions.schemas import WashSessionResponse
from app.modules.wash_sessions.service import get_active_session, get_session

router = APIRouter(prefix="/wash-sessions", tags=["wash-sessions"])
Db = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/active", response_model=WashSessionResponse)
async def active(db: Db, user: CurrentUser) -> WashSessionResponse:
    return await get_active_session(db, user=user)


@router.get("/{session_id}", response_model=WashSessionResponse)
async def read(session_id: UUID, db: Db, user: CurrentUser) -> WashSessionResponse:
    return await get_session(db, session_id=session_id, user=user)
