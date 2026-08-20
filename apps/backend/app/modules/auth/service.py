import hashlib
import secrets

import phonenumbers
from fastapi import HTTPException, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import create_token, decode_token, verify_password
from app.modules.auth.schemas import TokenPair
from app.modules.users.repository import get_or_create_user, get_user_by_username

OTP_TTL_SECONDS = 300


def normalize_phone(raw_phone: str) -> str:
    try:
        parsed = phonenumbers.parse(raw_phone, "BY")
    except phonenumbers.NumberParseException as exc:
        raise HTTPException(status_code=422, detail="Invalid phone number") from exc
    if not phonenumbers.is_valid_number(parsed):
        raise HTTPException(status_code=422, detail="Invalid phone number")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def _otp_hash(phone: str, code: str) -> str:
    secret = get_settings().secret_key
    return hashlib.sha256(f"{secret}:{phone}:{code}".encode()).hexdigest()


async def request_code(redis: Redis, raw_phone: str) -> None:
    settings = get_settings()
    phone = normalize_phone(raw_phone)
    code = (
        settings.auth_dev_code
        if not settings.is_production and settings.auth_dev_code
        else f"{secrets.randbelow(1_000_000):06d}"
    )
    await redis.setex(f"otp:{phone}", OTP_TTL_SECONDS, _otp_hash(phone, code))
    # Production adapter must send the code via an approved SMS provider.
    if not settings.is_production:
        print(f"[DEV OTP] {phone}: {code}")


async def verify_code(db: AsyncSession, redis: Redis, raw_phone: str, code: str) -> TokenPair:
    phone = normalize_phone(raw_phone)
    expected_hash = await redis.get(f"otp:{phone}")
    if expected_hash is None or not secrets.compare_digest(
        expected_hash,
        _otp_hash(phone, code),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired code",
        )
    await redis.delete(f"otp:{phone}")
    user = await get_or_create_user(db, phone)
    return TokenPair(
        access_token=create_token(subject=user.id, token_type="access"),
        refresh_token=create_token(subject=user.id, token_type="refresh"),
    )


async def login_with_password(
    db: AsyncSession,
    raw_username: str,
    password: str,
) -> TokenPair:
    username = raw_username.strip().lower()
    user = await get_user_by_username(db, username)
    if (
        user is None
        or user.password_hash is None
        or not user.is_active
        or not verify_password(password, user.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    return TokenPair(
        access_token=create_token(subject=user.id, token_type="access"),
        refresh_token=create_token(subject=user.id, token_type="refresh"),
    )


def refresh_tokens(refresh_token: str) -> TokenPair:
    user_id = decode_token(refresh_token, expected_type="refresh")
    return TokenPair(
        access_token=create_token(subject=user_id, token_type="access"),
        refresh_token=create_token(subject=user_id, token_type="refresh"),
    )
