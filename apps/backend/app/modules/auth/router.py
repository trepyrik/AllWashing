from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import bearer, get_current_user
from app.core.redis_client import provide_redis
from app.modules.auth.schemas import (
    PasswordChangeRequest,
    PasswordLoginRequest,
    PasswordResetCompleteRequest,
    PasswordResetRequest,
    PasswordResetRequestedResponse,
    PasswordResetVerifiedResponse,
    PasswordResetVerifyRequest,
    RefreshRequest,
    RegisterRequest,
    RegistrationEmailAcceptedResponse,
    RegistrationEmailRequest,
    RegistrationEmailVerifyRequest,
    RegistrationPhoneVerifiedResponse,
    RequestCodeRequest,
    RequestCodeResponse,
    TokenPair,
    VerifyCodeRequest,
)
from app.modules.auth.service import (
    OTP_TTL_SECONDS,
    REGISTRATION_TTL_SECONDS,
    RESET_PROOF_TTL_SECONDS,
    change_password,
    complete_password_reset,
    password_login,
    refresh_tokens,
    register_user,
    request_code,
    request_password_reset,
    request_registration_email,
    request_registration_phone,
    revoke_token,
    verify_code,
    verify_password_reset,
    verify_registration_email,
    verify_registration_phone,
)
from app.modules.users.models import User

router = APIRouter(prefix="/auth", tags=["auth"])
Db = Annotated[AsyncSession, Depends(get_db)]
RedisDependency = Annotated[Redis, Depends(provide_redis)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.post(
    "/request-code", response_model=RequestCodeResponse, status_code=status.HTTP_202_ACCEPTED
)
async def request_otp(payload: RequestCodeRequest, redis: RedisDependency) -> RequestCodeResponse:
    challenge_id = await request_code(redis, payload.phone)
    return RequestCodeResponse(challenge_id=challenge_id)


@router.post("/verify-code", response_model=TokenPair)
async def verify_otp(payload: VerifyCodeRequest, db: Db, redis: RedisDependency) -> TokenPair:
    return await verify_code(db, redis, payload.phone, payload.code)


@router.post(
    "/registration/phone/request-code",
    response_model=RequestCodeResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def registration_phone_request(
    payload: RequestCodeRequest, redis: RedisDependency
) -> RequestCodeResponse:
    challenge_id = await request_registration_phone(redis, payload.phone)
    return RequestCodeResponse(challenge_id=challenge_id)


@router.post("/registration/phone/verify", response_model=RegistrationPhoneVerifiedResponse)
async def registration_phone_verify(
    payload: VerifyCodeRequest, redis: RedisDependency
) -> RegistrationPhoneVerifiedResponse:
    token = await verify_registration_phone(redis, payload.phone, payload.code)
    return RegistrationPhoneVerifiedResponse(
        registration_token=token, expires_in_seconds=REGISTRATION_TTL_SECONDS
    )


@router.post(
    "/registration/email/request-verification",
    response_model=RegistrationEmailAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def registration_email_request(
    payload: RegistrationEmailRequest, redis: RedisDependency
) -> RegistrationEmailAcceptedResponse:
    challenge_id = await request_registration_email(
        redis,
        registration_token=payload.registration_token,
        raw_email=payload.email,
    )
    return RegistrationEmailAcceptedResponse(
        challenge_id=challenge_id, expires_in_seconds=OTP_TTL_SECONDS
    )


@router.post("/registration/email/verify", status_code=status.HTTP_204_NO_CONTENT)
async def registration_email_verify(
    payload: RegistrationEmailVerifyRequest, redis: RedisDependency
) -> Response:
    await verify_registration_email(
        redis,
        registration_token=payload.registration_token,
        challenge_id=payload.challenge_id,
        code=payload.code,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/register", response_model=TokenPair, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, db: Db, redis: RedisDependency) -> TokenPair:
    return await register_user(
        db,
        redis,
        registration_token=payload.registration_token,
        username=payload.username,
        email=payload.email,
        password=payload.password,
        first_name=payload.first_name,
        last_name=payload.last_name,
        terms_accepted=payload.terms_accepted,
    )


@router.post("/login/password", response_model=TokenPair)
async def login_password(
    payload: PasswordLoginRequest, request: Request, db: Db, redis: RedisDependency
) -> TokenPair:
    client_ip = request.client.host if request.client else "unknown"
    return await password_login(
        db, redis, login=payload.login, password=payload.password, client_ip=client_ip
    )


@router.post(
    "/password/reset/request",
    response_model=PasswordResetRequestedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def password_reset_request(
    payload: PasswordResetRequest, db: Db, redis: RedisDependency
) -> PasswordResetRequestedResponse:
    request_id = await request_password_reset(db, redis, identifier=payload.identifier)
    return PasswordResetRequestedResponse(request_id=request_id, expires_in_seconds=OTP_TTL_SECONDS)


@router.post("/password/reset/verify", response_model=PasswordResetVerifiedResponse)
async def password_reset_verify(
    payload: PasswordResetVerifyRequest, redis: RedisDependency
) -> PasswordResetVerifiedResponse:
    reset_token = await verify_password_reset(
        redis, request_id=payload.request_id, code=payload.code
    )
    return PasswordResetVerifiedResponse(
        reset_token=reset_token, expires_in_seconds=RESET_PROOF_TTL_SECONDS
    )


@router.post("/password/reset/complete", status_code=status.HTTP_204_NO_CONTENT)
async def password_reset_complete(
    payload: PasswordResetCompleteRequest, db: Db, redis: RedisDependency
) -> Response:
    await complete_password_reset(
        db, redis, reset_token=payload.reset_token, new_password=payload.new_password
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/password/change", response_model=TokenPair)
async def password_change(payload: PasswordChangeRequest, db: Db, user: CurrentUser) -> TokenPair:
    return await change_password(
        db,
        user=user,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )


@router.post("/refresh", response_model=TokenPair)
async def refresh(payload: RefreshRequest, db: Db, redis: RedisDependency) -> TokenPair:
    return await refresh_tokens(db, redis, payload.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    redis: RedisDependency,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    payload: RefreshRequest | None = None,
) -> Response:
    if credentials is not None:
        await revoke_token(redis, credentials.credentials, expected_type="access")
    if payload is not None:
        await revoke_token(redis, payload.refresh_token, expected_type="refresh")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
