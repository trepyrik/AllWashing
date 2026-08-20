from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.redis_client import get_redis
from app.modules.auth.schemas import (
    PasswordLoginRequest,
    RefreshRequest,
    RequestCodeRequest,
    RequestCodeResponse,
    TokenPair,
    VerifyCodeRequest,
)
from app.modules.auth.service import (
    login_with_password,
    refresh_tokens,
    request_code,
    verify_code,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenPair)
async def password_login(
    payload: PasswordLoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenPair:
    return await login_with_password(db, payload.username, payload.password)


@router.post(
    "/request-code",
    response_model=RequestCodeResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def request_otp(
    payload: RequestCodeRequest,
    redis: Annotated[Redis, Depends(get_redis)],
) -> RequestCodeResponse:
    await request_code(redis, payload.phone)
    return RequestCodeResponse()


@router.post("/verify-code", response_model=TokenPair)
async def verify_otp(
    payload: VerifyCodeRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> TokenPair:
    return await verify_code(db, redis, payload.phone, payload.code)


@router.post("/refresh", response_model=TokenPair)
async def refresh(payload: RefreshRequest) -> TokenPair:
    return refresh_tokens(payload.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout() -> Response:
    # Sprint 1: persist refresh-token JTIs and revoke them here.
    return Response(status_code=status.HTTP_204_NO_CONTENT)
