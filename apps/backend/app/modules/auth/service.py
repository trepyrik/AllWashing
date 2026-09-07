import hashlib
import hmac
import json
import re
import secrets
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

import phonenumbers
from email_validator import EmailNotValidError, validate_email
from fastapi import HTTPException, status
from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppEnvironment, Settings, get_settings
from app.core.secrets import application_secret
from app.core.security import (
    TokenType,
    create_token,
    decode_token_payload,
    hash_password,
    verify_password,
)
from app.integrations.email.factory import get_email_provider
from app.integrations.sms.factory import get_sms_delivery_service
from app.modules.auth.schemas import TokenPair
from app.modules.users.models import User
from app.modules.users.repository import (
    get_user_by_email,
    get_user_by_id,
    get_user_by_phone,
    get_user_by_username,
)

OTP_TTL_SECONDS = 300
REGISTRATION_TTL_SECONDS = 1800
RESET_PROOF_TTL_SECONDS = 600
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60
OTP_REQUEST_LIMIT = 10
PASSWORD_FAILURE_LIMIT = 5
PASSWORD_FAILURE_WINDOW_SECONDS = 900
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._]{1,30}[A-Za-z0-9]$")
RESERVED_USERNAMES = frozenset(
    {"admin", "administrator", "allwashing", "api", "help", "owner", "root", "support"}
)
_DUMMY_PASSWORD_HASH = hash_password("not-a-real-account-password")
DeliveryChannel = Literal["sms", "email"]


def normalize_phone(raw_phone: str) -> str:
    try:
        parsed = phonenumbers.parse(raw_phone, "BY")
    except phonenumbers.NumberParseException as exc:
        raise HTTPException(status_code=422, detail="Invalid phone number") from exc
    if (
        not phonenumbers.is_valid_number(parsed)
        or phonenumbers.region_code_for_number(parsed) != "BY"
        or phonenumbers.number_type(parsed) != phonenumbers.PhoneNumberType.MOBILE
    ):
        raise HTTPException(status_code=422, detail="Invalid phone number")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def normalize_email(raw_email: str) -> tuple[str, str]:
    email = raw_email.strip()
    try:
        result = validate_email(email, check_deliverability=False)
    except EmailNotValidError as exc:
        raise HTTPException(status_code=422, detail="Invalid email address") from exc
    return email, result.normalized


def normalize_username(raw_username: str) -> tuple[str, str]:
    username = raw_username.strip()
    if not USERNAME_PATTERN.fullmatch(username):
        raise HTTPException(status_code=422, detail="Invalid username")
    normalized = username.lower()
    if normalized in RESERVED_USERNAMES:
        raise HTTPException(status_code=422, detail="Invalid username")
    return username, normalized


def issue_tokens(user: User) -> TokenPair:
    return TokenPair(
        access_token=create_token(
            subject=user.id, token_type="access", session_version=user.session_version
        ),
        refresh_token=create_token(
            subject=user.id, token_type="refresh", session_version=user.session_version
        ),
    )


def _opaque_key(prefix: str, value: str) -> str:
    digest = hashlib.sha256(value.encode()).hexdigest()
    return f"auth:{prefix}:{digest}"


def _target_key(prefix: str, purpose: str, target: str) -> str:
    digest = hashlib.sha256(f"{purpose}:{target}".encode()).hexdigest()
    return f"auth:{prefix}:{digest}"


def _code_digest(*, purpose: str, target: str, code: str) -> str:
    message = f"{purpose}:{target}:{code}".encode()
    return hmac.new(application_secret().encode(), message, hashlib.sha256).hexdigest()


def _configured_code(kind: str) -> str:
    settings = get_settings()
    configured = settings.email_dev_code if kind == "email" else settings.auth_dev_code
    if settings.env in {AppEnvironment.DEVELOPMENT, AppEnvironment.TEST} and configured:
        return configured
    return f"{secrets.randbelow(1_000_000):06d}"


async def _deliver_sms_code(
    *, phone: str, code: str, request_id: str, suppress_failure: bool = False
) -> None:
    settings = get_settings()
    try:
        result = await get_sms_delivery_service(settings).send_otp(
            phone=phone,
            message=settings.sms_message_template.format(code=code),
            request_id=request_id,
        )
    except RuntimeError:
        if suppress_failure:
            return
        raise HTTPException(status_code=503, detail="Unable to send verification code") from None
    if not result.accepted and not suppress_failure:
        raise HTTPException(status_code=503, detail="Unable to send verification code")


async def _enforce_request_limits(redis: Redis, *, purpose: str, target: str) -> None:
    cooldown_key = _target_key("cooldown", purpose, target)
    if not await redis.set(cooldown_key, "1", ex=OTP_RESEND_COOLDOWN_SECONDS, nx=True):
        raise HTTPException(status_code=429, detail="Please wait before requesting another code")
    rate_key = _target_key("requests", purpose, target)
    count = await redis.incr(rate_key)
    if count == 1:
        await redis.expire(rate_key, 3600)
    if count > OTP_REQUEST_LIMIT:
        raise HTTPException(status_code=429, detail="Too many verification requests")


async def _store_challenge(
    redis: Redis,
    *,
    challenge_id: str,
    purpose: str,
    target: str,
    code: str,
    delivery_channel: DeliveryChannel,
    context: dict[str, Any] | None = None,
) -> None:
    record = {
        "purpose": purpose,
        "target": target,
        "digest": _code_digest(purpose=purpose, target=target, code=code),
        "delivery_channel": delivery_channel,
        "context": context or {},
    }
    await redis.setex(_opaque_key("challenge", challenge_id), OTP_TTL_SECONDS, json.dumps(record))


async def _create_challenge(
    redis: Redis,
    *,
    purpose: str,
    target: str,
    code: str,
    delivery_channel: DeliveryChannel,
    context: dict[str, Any] | None = None,
) -> str:
    challenge_id = secrets.token_urlsafe(32)
    await _store_challenge(
        redis,
        challenge_id=challenge_id,
        purpose=purpose,
        target=target,
        code=code,
        delivery_channel=delivery_channel,
        context=context,
    )
    return challenge_id


async def _consume_challenge(
    redis: Redis,
    *,
    challenge_id: str,
    purpose: str,
    code: str,
) -> dict[str, Any]:
    key = _opaque_key("challenge", challenge_id)
    raw = await redis.get(key)
    if raw is None:
        raise HTTPException(status_code=401, detail="Invalid or expired code")
    try:
        record = json.loads(raw)
        target = str(record["target"])
        stored_purpose = str(record["purpose"])
        digest = str(record["digest"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        await redis.delete(key)
        raise HTTPException(status_code=401, detail="Invalid or expired code") from exc
    if stored_purpose != purpose or not secrets.compare_digest(
        digest, _code_digest(purpose=purpose, target=target, code=code)
    ):
        attempts_key = _opaque_key("attempts", challenge_id)
        attempts = await redis.incr(attempts_key)
        if attempts == 1:
            await redis.expire(attempts_key, OTP_TTL_SECONDS)
        if attempts >= OTP_MAX_ATTEMPTS:
            await redis.delete(key, attempts_key)
        raise HTTPException(status_code=401, detail="Invalid or expired code")
    consumed = await redis.getdel(key)
    if consumed is None:
        raise HTTPException(status_code=401, detail="Invalid or expired code")
    await redis.delete(_opaque_key("attempts", challenge_id))
    context = record.get("context")
    if not isinstance(context, dict):
        raise HTTPException(status_code=401, detail="Invalid or expired code")
    return {"target": target, "context": context}


def _challenge_unavailable() -> HTTPException:
    return HTTPException(status_code=404, detail="Development challenge is unavailable")


async def get_development_challenge(
    redis: Redis,
    *,
    challenge_id: str,
    settings: Settings | None = None,
) -> tuple[str, int]:
    """Return only a configured fake-provider code for an active development challenge."""
    config = settings or get_settings()
    if config.env != AppEnvironment.DEVELOPMENT or not config.dev_auth_diagnostics:
        raise _challenge_unavailable()

    key = _opaque_key("challenge", challenge_id)
    raw = await redis.get(key)
    if raw is None:
        raise _challenge_unavailable()
    ttl = await redis.ttl(key)
    if ttl <= 0:
        raise _challenge_unavailable()

    try:
        record = json.loads(raw)
        purpose = str(record["purpose"])
        target = str(record["target"])
        digest = str(record["digest"])
        delivery_channel = str(record["delivery_channel"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise _challenge_unavailable() from exc

    if delivery_channel == "sms":
        configured_code = config.auth_dev_code
        provider_is_fake = config.sms_provider == "fake"
    elif delivery_channel == "email":
        configured_code = config.email_dev_code
        provider_is_fake = config.email_provider == "fake"
    else:
        raise _challenge_unavailable()

    # Reset requests remain account-enumeration resistant when delivery preferences differ.
    if purpose == "password_reset":
        provider_is_fake = config.sms_provider == "fake" and config.email_provider == "fake"
    if not provider_is_fake or configured_code is None:
        raise _challenge_unavailable()
    if not secrets.compare_digest(
        digest,
        _code_digest(purpose=purpose, target=target, code=configured_code),
    ):
        raise _challenge_unavailable()
    return configured_code, min(ttl, OTP_TTL_SECONDS)


async def request_code(redis: Redis, raw_phone: str) -> str:
    phone = normalize_phone(raw_phone)
    purpose = "login_phone"
    await _enforce_request_limits(redis, purpose=purpose, target=phone)
    code = _configured_code("sms")
    challenge_id = await _create_challenge(
        redis,
        purpose=purpose,
        target=phone,
        code=code,
        delivery_channel="sms",
    )
    await redis.setex(_target_key("pointer", purpose, phone), OTP_TTL_SECONDS, challenge_id)
    await _deliver_sms_code(phone=phone, code=code, request_id=challenge_id)
    return challenge_id


async def verify_code(db: AsyncSession, redis: Redis, raw_phone: str, code: str) -> TokenPair:
    phone = normalize_phone(raw_phone)
    purpose = "login_phone"
    pointer_key = _target_key("pointer", purpose, phone)
    challenge_id = await redis.get(pointer_key)
    if challenge_id is None:
        raise HTTPException(status_code=401, detail="Invalid or expired code")
    await _consume_challenge(redis, challenge_id=challenge_id, purpose=purpose, code=code)
    await redis.delete(pointer_key)
    user = await get_user_by_phone(db, phone)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid or expired code")
    if user.phone_verified_at is None:
        user.phone_verified_at = datetime.now(UTC)
        await db.commit()
    return issue_tokens(user)


async def request_registration_phone(redis: Redis, raw_phone: str) -> str:
    phone = normalize_phone(raw_phone)
    purpose = "registration_phone"
    await _enforce_request_limits(redis, purpose=purpose, target=phone)
    code = _configured_code("sms")
    challenge_id = await _create_challenge(
        redis,
        purpose=purpose,
        target=phone,
        code=code,
        delivery_channel="sms",
    )
    await redis.setex(_target_key("pointer", purpose, phone), OTP_TTL_SECONDS, challenge_id)
    await _deliver_sms_code(phone=phone, code=code, request_id=challenge_id)
    return challenge_id


async def verify_registration_phone(redis: Redis, raw_phone: str, code: str) -> str:
    phone = normalize_phone(raw_phone)
    purpose = "registration_phone"
    pointer_key = _target_key("pointer", purpose, phone)
    challenge_id = await redis.get(pointer_key)
    if challenge_id is None:
        raise HTTPException(status_code=401, detail="Invalid or expired code")
    await _consume_challenge(redis, challenge_id=challenge_id, purpose=purpose, code=code)
    await redis.delete(pointer_key)
    registration_token = secrets.token_urlsafe(32)
    session = {"phone": phone, "phone_verified": True, "email_verified": False}
    await redis.setex(
        _opaque_key("registration", registration_token),
        REGISTRATION_TTL_SECONDS,
        json.dumps(session),
    )
    return registration_token


async def request_registration_email(
    redis: Redis, *, registration_token: str, raw_email: str
) -> str:
    session_key = _opaque_key("registration", registration_token)
    if await redis.get(session_key) is None:
        raise HTTPException(status_code=401, detail="Registration session expired")
    email, normalized = normalize_email(raw_email)
    purpose = "registration_email"
    await _enforce_request_limits(redis, purpose=purpose, target=normalized)
    code = _configured_code("email")
    challenge_id = await _create_challenge(
        redis,
        purpose=purpose,
        target=normalized,
        code=code,
        delivery_channel="email",
        context={"session_key": session_key, "email": email},
    )
    await get_email_provider().send_verification_email(email=email, code=code)
    return challenge_id


async def verify_registration_email(
    redis: Redis, *, registration_token: str, challenge_id: str, code: str
) -> None:
    session_key = _opaque_key("registration", registration_token)
    result = await _consume_challenge(
        redis, challenge_id=challenge_id, purpose="registration_email", code=code
    )
    context = result["context"]
    if context.get("session_key") != session_key:
        raise HTTPException(status_code=401, detail="Invalid verification proof")
    raw = await redis.get(session_key)
    if raw is None:
        raise HTTPException(status_code=401, detail="Registration session expired")
    session = json.loads(raw)
    session.update(
        {
            "email": str(context["email"]),
            "email_normalized": result["target"],
            "email_verified": True,
        }
    )
    ttl = await redis.ttl(session_key)
    await redis.setex(session_key, max(1, ttl), json.dumps(session))


async def register_user(
    db: AsyncSession,
    redis: Redis,
    *,
    registration_token: str,
    username: str,
    email: str,
    password: str,
    first_name: str,
    last_name: str,
    terms_accepted: bool,
) -> TokenPair:
    if not terms_accepted:
        raise HTTPException(status_code=422, detail="Terms must be accepted")
    session_key = _opaque_key("registration", registration_token)
    raw = await redis.get(session_key)
    if raw is None:
        raise HTTPException(status_code=401, detail="Registration session expired")
    session = json.loads(raw)
    if not session.get("phone_verified"):
        raise HTTPException(status_code=401, detail="Phone verification is required")
    _, email_key = normalize_email(email)
    display_username, normalized_username = normalize_username(username)
    if await get_user_by_phone(db, str(session["phone"])) is not None:
        raise HTTPException(status_code=409, detail="Этот номер уже зарегистрирован.")
    if await get_user_by_email(db, email_key) is not None:
        raise HTTPException(status_code=409, detail="Этот email уже используется.")
    if await get_user_by_username(db, normalized_username) is not None:
        raise HTTPException(status_code=409, detail="Такой логин уже занят.")
    now = datetime.now(UTC)
    user = User(
        phone=str(session["phone"]),
        phone_verified_at=now,
        email=email_key,
        email_normalized=email_key,
        email_verified_at=None,
        username=display_username,
        username_normalized=normalized_username,
        password_hash=hash_password(password),
        first_name=first_name.strip(),
        last_name=last_name.strip(),
    )
    if not user.first_name or not user.last_name:
        raise HTTPException(status_code=422, detail="First and last name are required")
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Account details are unavailable") from exc
    await db.refresh(user)
    await redis.delete(session_key)
    return issue_tokens(user)


async def password_login(
    db: AsyncSession,
    redis: Redis,
    *,
    login: str,
    password: str,
    client_ip: str,
) -> TokenPair:
    try:
        _, normalized = normalize_username(login)
    except HTTPException:
        normalized = login.strip().lower()
    limiter_keys = (
        _target_key("password-failures-ip", "password_login", client_ip),
        _target_key("password-failures-account", "password_login", normalized),
    )
    failures = [int(value or 0) for value in await redis.mget(limiter_keys)]
    if any(value >= PASSWORD_FAILURE_LIMIT for value in failures):
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again later.")
    user = await get_user_by_username(db, normalized)
    password_hash = user.password_hash if user and user.password_hash else _DUMMY_PASSWORD_HASH
    valid = verify_password(password_hash, password)
    if user is None or not valid or not user.is_active:
        for limiter_key in limiter_keys:
            count = await redis.incr(limiter_key)
            if count == 1:
                await redis.expire(limiter_key, PASSWORD_FAILURE_WINDOW_SECONDS)
        raise HTTPException(status_code=401, detail="Неверный логин или пароль.")
    await redis.delete(*limiter_keys)
    return issue_tokens(user)


async def request_password_reset(db: AsyncSession, redis: Redis, *, identifier: str) -> str:
    value = identifier.strip()
    user: User | None = None
    if "@" in value:
        try:
            _, normalized = normalize_email(value)
        except HTTPException:
            normalized = value.lower()
        user = await get_user_by_email(db, normalized)
    elif value.startswith("+") or value.isdigit():
        try:
            normalized = normalize_phone(value)
        except HTTPException:
            normalized = value
        user = await get_user_by_phone(db, normalized)
    else:
        try:
            _, normalized = normalize_username(value)
        except HTTPException:
            normalized = value.lower()
        user = await get_user_by_username(db, normalized)
    request_id = secrets.token_urlsafe(32)
    delivery_channel: DeliveryChannel = "email" if user and user.email_verified_at else "sms"
    code = _configured_code(delivery_channel)
    target = str(user.id) if user else secrets.token_hex(16)
    await _store_challenge(
        redis,
        challenge_id=request_id,
        purpose="password_reset",
        target=target,
        code=code,
        delivery_channel=delivery_channel,
        context={"user_id": str(user.id) if user else None},
    )
    if user and user.email and user.email_verified_at:
        await get_email_provider().send_password_reset_email(email=user.email, code=code)
    elif user and user.phone_verified_at:
        await _deliver_sms_code(
            phone=user.phone,
            code=code,
            request_id=request_id,
            suppress_failure=True,
        )
    return request_id


async def verify_password_reset(redis: Redis, *, request_id: str, code: str) -> str:
    result = await _consume_challenge(
        redis, challenge_id=request_id, purpose="password_reset", code=code
    )
    user_id = result["context"].get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid or expired code")
    reset_token = secrets.token_urlsafe(32)
    await redis.setex(
        _opaque_key("password-reset", reset_token), RESET_PROOF_TTL_SECONDS, str(user_id)
    )
    return reset_token


async def complete_password_reset(
    db: AsyncSession, redis: Redis, *, reset_token: str, new_password: str
) -> None:
    raw_user_id = await redis.getdel(_opaque_key("password-reset", reset_token))
    if raw_user_id is None:
        raise HTTPException(status_code=401, detail="Invalid or expired reset proof")
    user = await get_user_by_id(db, UUID(raw_user_id))
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid or expired reset proof")
    user.password_hash = hash_password(new_password)
    user.session_version += 1
    await db.commit()


async def change_password(
    db: AsyncSession, *, user: User, current_password: str, new_password: str
) -> TokenPair:
    stored_user = await get_user_by_id(db, user.id)
    if (
        stored_user is None
        or not stored_user.password_hash
        or not verify_password(stored_user.password_hash, current_password)
    ):
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    stored_user.password_hash = hash_password(new_password)
    stored_user.session_version += 1
    await db.commit()
    return issue_tokens(stored_user)


async def request_email_change(redis: Redis, *, user: User, raw_email: str) -> str:
    email, normalized = normalize_email(raw_email)
    purpose = "change_email"
    await _enforce_request_limits(redis, purpose=purpose, target=normalized)
    code = _configured_code("email")
    challenge_id = await _create_challenge(
        redis,
        purpose=purpose,
        target=normalized,
        code=code,
        delivery_channel="email",
        context={"user_id": str(user.id), "email": email},
    )
    await get_email_provider().send_verification_email(email=email, code=code)
    return challenge_id


async def verify_email_change(
    db: AsyncSession, redis: Redis, *, user: User, challenge_id: str, code: str
) -> None:
    result = await _consume_challenge(
        redis, challenge_id=challenge_id, purpose="change_email", code=code
    )
    if result["context"].get("user_id") != str(user.id):
        raise HTTPException(status_code=401, detail="Invalid verification proof")
    stored_user = await get_user_by_id(db, user.id)
    if stored_user is None:
        raise HTTPException(status_code=401, detail="User is unavailable")
    old_email = stored_user.email if stored_user.email_verified_at else None
    stored_user.email = str(result["context"]["email"])
    stored_user.email_normalized = result["target"]
    stored_user.email_verified_at = datetime.now(UTC)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Email address is unavailable") from exc
    if old_email and old_email != stored_user.email:
        await get_email_provider().send_security_notification(
            email=old_email,
            message="Email-адрес аккаунта AllWashing был изменён.",
        )


async def request_phone_change(redis: Redis, *, user: User, raw_phone: str) -> str:
    phone = normalize_phone(raw_phone)
    purpose = "change_phone"
    await _enforce_request_limits(redis, purpose=purpose, target=phone)
    code = _configured_code("sms")
    challenge_id = await _create_challenge(
        redis,
        purpose=purpose,
        target=phone,
        code=code,
        delivery_channel="sms",
        context={"user_id": str(user.id)},
    )
    await _deliver_sms_code(phone=phone, code=code, request_id=challenge_id)
    return challenge_id


async def verify_phone_change(
    db: AsyncSession, redis: Redis, *, user: User, challenge_id: str, code: str
) -> None:
    result = await _consume_challenge(
        redis, challenge_id=challenge_id, purpose="change_phone", code=code
    )
    if result["context"].get("user_id") != str(user.id):
        raise HTTPException(status_code=401, detail="Invalid verification proof")
    stored_user = await get_user_by_id(db, user.id)
    if stored_user is None:
        raise HTTPException(status_code=401, detail="User is unavailable")
    stored_user.phone = result["target"]
    stored_user.phone_verified_at = datetime.now(UTC)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Phone number is unavailable") from exc


async def revoke_token(redis: Redis, token: str, *, expected_type: TokenType) -> None:
    payload = decode_token_payload(token, expected_type=expected_type)
    ttl = max(1, int(float(payload["exp"]) - datetime.now(UTC).timestamp()))
    await redis.setex(f"jwt:revoked:{payload['jti']}", ttl, "1")


async def refresh_tokens(db: AsyncSession, redis: Redis, refresh_token: str) -> TokenPair:
    payload = decode_token_payload(refresh_token, expected_type="refresh")
    if await redis.exists(f"jwt:revoked:{payload['jti']}"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token was revoked"
        )
    user = await get_user_by_id(db, UUID(str(payload["sub"])))
    if user is None or not user.is_active or int(payload.get("sv", 0)) != user.session_version:
        raise HTTPException(status_code=401, detail="Refresh session is unavailable")
    await revoke_token(redis, refresh_token, expected_type="refresh")
    return issue_tokens(user)
