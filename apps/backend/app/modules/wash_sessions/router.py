from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.modules.payments.schemas import IDEMPOTENCY_KEY_PATTERN
from app.modules.users.models import User
from app.modules.wash_sessions.schemas import (
    TopUpOptionsResponse,
    WashSessionResponse,
    WashSessionTopUpCreate,
    WashSessionTopUpResponse,
)
from app.modules.wash_sessions.service import get_active_session, get_session
from app.modules.wash_sessions.top_up_service import create_top_up, get_top_up, get_top_up_options

router = APIRouter(prefix="/wash-sessions", tags=["wash-sessions"])
Db = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/active", response_model=WashSessionResponse)
async def active(db: Db, user: CurrentUser) -> WashSessionResponse:
    return await get_active_session(db, user=user)


@router.get("/{session_id}", response_model=WashSessionResponse)
async def read(session_id: UUID, db: Db, user: CurrentUser) -> WashSessionResponse:
    return await get_session(db, session_id=session_id, user=user)


@router.get("/{session_id}/top-up-options", response_model=TopUpOptionsResponse)
async def top_up_options(session_id: UUID, db: Db, user: CurrentUser) -> TopUpOptionsResponse:
    return await get_top_up_options(db, session_id=session_id, user=user)


@router.post("/{session_id}/top-ups", response_model=WashSessionTopUpResponse, status_code=201)
async def create_session_top_up(
    session_id: UUID,
    payload: WashSessionTopUpCreate,
    db: Db,
    user: CurrentUser,
    idempotency_key: Annotated[
        str,
        Header(
            alias="Idempotency-Key", min_length=8, max_length=128, pattern=IDEMPOTENCY_KEY_PATTERN
        ),
    ],
) -> WashSessionTopUpResponse:
    return await create_top_up(
        db, session_id=session_id, user=user, payload=payload, idempotency_key=idempotency_key
    )


@router.get("/{session_id}/top-ups/{top_up_id}", response_model=WashSessionTopUpResponse)
async def read_session_top_up(
    session_id: UUID, top_up_id: UUID, db: Db, user: CurrentUser
) -> WashSessionTopUpResponse:
    return await get_top_up(db, session_id=session_id, top_up_id=top_up_id, user=user)
