from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import bearer
from app.core.redis_client import provide_redis
from app.modules.auth.schemas import (
    RefreshRequest,
    RequestCodeRequest,
    RequestCodeResponse,
    TokenPair,
    VerifyCodeRequest,
)
from app.modules.auth.service import refresh_tokens, request_code, revoke_token, verify_code

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/request-code", response_model=RequestCodeResponse, status_code=status.HTTP_202_ACCEPTED
)
async def request_otp(
    payload: RequestCodeRequest,
    redis: Annotated[Redis, Depends(provide_redis)],
) -> RequestCodeResponse:
    await request_code(redis, payload.phone)
    return RequestCodeResponse()


@router.post("/verify-code", response_model=TokenPair)
async def verify_otp(
    payload: VerifyCodeRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(provide_redis)],
) -> TokenPair:
    return await verify_code(db, redis, payload.phone, payload.code)


@router.post("/refresh", response_model=TokenPair)
async def refresh(
    payload: RefreshRequest, redis: Annotated[Redis, Depends(provide_redis)]
) -> TokenPair:
    return await refresh_tokens(redis, payload.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    redis: Annotated[Redis, Depends(provide_redis)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    payload: RefreshRequest | None = None,
) -> Response:
    if credentials is not None:
        await revoke_token(redis, credentials.credentials, expected_type="access")
    if payload is not None:
        await revoke_token(redis, payload.refresh_token, expected_type="refresh")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
