from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

import jwt
from fastapi import HTTPException, status

from app.core.config import get_settings
from app.core.secrets import application_secret

TokenType = Literal["access", "refresh"]
ALGORITHM = "HS256"


def create_token(*, subject: UUID, token_type: TokenType) -> str:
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
