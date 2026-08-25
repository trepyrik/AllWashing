from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import HTTPException, status

from app.core.config import get_settings
from app.core.secrets import application_secret

TokenType = Literal["access", "refresh"]
ALGORITHM = "HS256"
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 128
_password_hasher = PasswordHasher(time_cost=3, memory_cost=65_536, parallelism=2)


def create_token(*, subject: UUID, token_type: TokenType, session_version: int = 0) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    expires = (
        now + timedelta(minutes=settings.access_token_minutes)
        if token_type == "access"
        else now + timedelta(days=settings.refresh_token_days)
    )
    payload: dict[str, Any] = {
        "sub": str(subject),
        "type": token_type,
        "iat": now,
        "exp": expires,
        "jti": str(uuid4()),
        "sv": session_version,
    }
    return jwt.encode(payload, application_secret(settings), algorithm=ALGORITHM)


def decode_token_payload(token: str, *, expected_type: TokenType) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, application_secret(), algorithms=[ALGORITHM])
        if payload.get("type") != expected_type:
            raise ValueError("unexpected token type")
        UUID(str(payload["sub"]))
        UUID(str(payload["jti"]))
        return payload
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        ) from exc


def decode_token(token: str, *, expected_type: TokenType) -> UUID:
    return UUID(str(decode_token_payload(token, expected_type=expected_type)["sub"]))


def validate_password(password: str) -> None:
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise ValueError(
            "Password must contain between "
            f"{PASSWORD_MIN_LENGTH} and {PASSWORD_MAX_LENGTH} characters"
        )


def hash_password(password: str) -> str:
    validate_password(password)
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False
