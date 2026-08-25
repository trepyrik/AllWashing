from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.redis_client import provide_redis
from app.modules.auth.service import (
    OTP_TTL_SECONDS,
    request_email_change,
    request_phone_change,
    verify_email_change,
    verify_phone_change,
)
from app.modules.users.models import User
from app.modules.users.repository import get_user_by_id
from app.modules.users.schemas import (
    ChallengeAcceptedResponse,
    ChangeEmailRequest,
    ChangeEmailVerifyRequest,
    ChangePhoneRequest,
    ChangePhoneVerifyRequest,
    ProfileUpdateRequest,
    UserResponse,
)

router = APIRouter(prefix="/users", tags=["users"])
Db = Annotated[AsyncSession, Depends(get_db)]
RedisDependency = Annotated[Redis, Depends(provide_redis)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/me", response_model=UserResponse)
async def me(user: CurrentUser) -> User:
    return user


@router.patch("/me", response_model=UserResponse)
async def update_me(payload: ProfileUpdateRequest, db: Db, user: CurrentUser) -> User:
    stored_user = await get_user_by_id(db, user.id)
    if stored_user is None:
        return user
    if payload.first_name is not None:
        stored_user.first_name = payload.first_name.strip() or None
    if payload.last_name is not None:
        stored_user.last_name = payload.last_name.strip() or None
    await db.commit()
    await db.refresh(stored_user)
    return stored_user


@router.post(
    "/me/email/request-change",
    response_model=ChallengeAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def email_change_request(
    payload: ChangeEmailRequest, redis: RedisDependency, user: CurrentUser
) -> ChallengeAcceptedResponse:
    challenge_id = await request_email_change(redis, user=user, raw_email=payload.email)
    return ChallengeAcceptedResponse(challenge_id=challenge_id, expires_in_seconds=OTP_TTL_SECONDS)


@router.post("/me/email/verify-change", status_code=status.HTTP_204_NO_CONTENT)
async def email_change_verify(
    payload: ChangeEmailVerifyRequest, db: Db, redis: RedisDependency, user: CurrentUser
) -> Response:
    await verify_email_change(
        db, redis, user=user, challenge_id=payload.challenge_id, code=payload.code
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/me/phone/request-change",
    response_model=ChallengeAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def phone_change_request(
    payload: ChangePhoneRequest, redis: RedisDependency, user: CurrentUser
) -> ChallengeAcceptedResponse:
    challenge_id = await request_phone_change(redis, user=user, raw_phone=payload.phone)
    return ChallengeAcceptedResponse(challenge_id=challenge_id, expires_in_seconds=OTP_TTL_SECONDS)


@router.post("/me/phone/verify-change", status_code=status.HTTP_204_NO_CONTENT)
async def phone_change_verify(
    payload: ChangePhoneVerifyRequest, db: Db, redis: RedisDependency, user: CurrentUser
) -> Response:
    await verify_phone_change(
        db, redis, user=user, challenge_id=payload.challenge_id, code=payload.code
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
