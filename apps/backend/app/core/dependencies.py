from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis

from app.core.database import SessionFactory
from app.core.redis_client import provide_redis
from app.core.security import decode_token_payload
from app.modules.users.models import User
from app.modules.users.repository import get_user_by_id

bearer = HTTPBearer(auto_error=False)


async def get_optional_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    redis: Annotated[Redis, Depends(provide_redis)],
) -> User | None:
    if credentials is None:
        return None
    payload = decode_token_payload(credentials.credentials, expected_type="access")
    if await redis.exists(f"jwt:revoked:{payload['jti']}"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token was revoked")
    user_id = UUID(str(payload["sub"]))
    async with SessionFactory() as auth_db:
        user = await get_user_by_id(auth_db, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User is unavailable")
    if int(payload.get("sv", 0)) != user.session_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session was revoked")
    return user


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    redis: Annotated[Redis, Depends(provide_redis)],
) -> User:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    payload = decode_token_payload(credentials.credentials, expected_type="access")
    if await redis.exists(f"jwt:revoked:{payload['jti']}"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token was revoked")
    user_id = UUID(str(payload["sub"]))
    async with SessionFactory() as auth_db:
        user = await get_user_by_id(auth_db, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User is unavailable")
    if int(payload.get("sv", 0)) != user.session_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session was revoked")
    return user
