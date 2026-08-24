import hashlib
import secrets
from datetime import UTC, datetime
from uuid import UUID

import phonenumbers
from fastapi import HTTPException, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.secrets import application_secret
from app.core.security import TokenType, create_token, decode_token_payload
from app.modules.auth.schemas import TokenPair
from app.modules.users.repository import get_or_create_user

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
    secret = application_secret()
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
    if expected_hash is None or not secrets.compare_digest(expected_hash, _otp_hash(phone, code)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired code"
        )
    await redis.delete(f"otp:{phone}")
    user = await get_or_create_user(db, phone)
    return TokenPair(
        access_token=create_token(subject=user.id, token_type="access"),
        refresh_token=create_token(subject=user.id, token_type="refresh"),
    )


async def revoke_token(redis: Redis, token: str, *, expected_type: TokenType) -> None:
    payload = decode_token_payload(token, expected_type=expected_type)
    ttl = max(1, int(float(payload["exp"]) - datetime.now(UTC).timestamp()))
    await redis.setex(f"jwt:revoked:{payload['jti']}", ttl, "1")


async def refresh_tokens(redis: Redis, refresh_token: str) -> TokenPair:
    payload = decode_token_payload(refresh_token, expected_type="refresh")
    if await redis.exists(f"jwt:revoked:{payload['jti']}"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token was revoked"
        )
    await revoke_token(redis, refresh_token, expected_type="refresh")
    user_id = UUID(str(payload["sub"]))
    return TokenPair(
        access_token=create_token(subject=user_id, token_type="access"),
        refresh_token=create_token(subject=user_id, token_type="refresh"),
    )
