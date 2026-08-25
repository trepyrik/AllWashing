import json
import secrets
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from app.core.config import AppEnvironment, Settings, get_settings
from app.core.redis_client import get_redis, provide_redis
from app.main import app
from app.modules.auth.dev_router import router as auth_dev_router
from app.modules.auth.service import (
    _consume_challenge,
    _opaque_key,
    _store_challenge,
    _target_key,
)

pytestmark = pytest.mark.integration

SMS_CODE = "135790"
EMAIL_CODE = "246801"
SECRET_KEY = "development-diagnostics-test-secret-key"


def development_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "secret_key": SECRET_KEY,
        "env": AppEnvironment.DEVELOPMENT,
        "dev_auth_diagnostics": True,
        "auth_dev_code": SMS_CODE,
        "email_dev_code": EMAIL_CODE,
        "sms_provider": "fake",
        "email_provider": "fake",
        "fake_payment_webhook_secret": "test-only-fake-payment-webhook-secret",
    }
    values.update(overrides)
    return Settings(**values)


def diagnostics_app(settings: Settings, redis: Redis) -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(auth_dev_router, prefix="/api/v1")
    test_app.dependency_overrides[get_settings] = lambda: settings
    test_app.dependency_overrides[provide_redis] = lambda: redis
    return test_app


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("delivery_channel", "purpose", "code"),
    [
        ("sms", "registration_phone", SMS_CODE),
        ("email", "registration_email", EMAIL_CODE),
    ],
)
async def test_diagnostics_returns_only_active_fake_provider_code_and_tracks_lifecycle(
    delivery_channel: str,
    purpose: str,
    code: str,
) -> None:
    redis = get_redis()
    challenge_id = secrets.token_urlsafe(32)
    key = _opaque_key("challenge", challenge_id)
    await _store_challenge(
        redis,
        challenge_id=challenge_id,
        purpose=purpose,
        target=f"diagnostic-{uuid4().hex}@example.test",
        code=code,
        delivery_channel=delivery_channel,  # type: ignore[arg-type]
    )
    try:
        raw = await redis.get(key)
        assert raw is not None
        record = json.loads(raw)
        assert set(record) == {"purpose", "target", "digest", "delivery_channel", "context"}
        assert f'"{code}"' not in raw

        await redis.expire(key, 37)
        local_app = diagnostics_app(development_settings(), redis)
        async with AsyncClient(
            transport=ASGITransport(app=local_app), base_url="http://test"
        ) as client:
            available = await client.get(f"/api/v1/dev/auth/challenges/{challenge_id}")
            assert available.status_code == 200
            assert available.json()["code"] == code
            assert 0 < available.json()["expires_in_seconds"] <= 37
            assert set(available.json()) == {"code", "expires_in_seconds"}

            await _consume_challenge(
                redis,
                challenge_id=challenge_id,
                purpose=purpose,
                code=code,
            )
            consumed = await client.get(f"/api/v1/dev/auth/challenges/{challenge_id}")
            assert consumed.status_code == 404
    finally:
        await redis.delete(key, _opaque_key("attempts", challenge_id))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "settings",
    [
        development_settings(dev_auth_diagnostics=False),
        development_settings(env=AppEnvironment.TEST),
        development_settings(sms_provider="smsby"),
    ],
)
async def test_sms_diagnostics_fail_closed(settings: Settings) -> None:
    redis = get_redis()
    challenge_id = secrets.token_urlsafe(32)
    key = _opaque_key("challenge", challenge_id)
    await _store_challenge(
        redis,
        challenge_id=challenge_id,
        purpose="login_phone",
        target="+375291234567",
        code=SMS_CODE,
        delivery_channel="sms",
    )
    try:
        local_app = diagnostics_app(settings, redis)
        async with AsyncClient(
            transport=ASGITransport(app=local_app), base_url="http://test"
        ) as client:
            response = await client.get(f"/api/v1/dev/auth/challenges/{challenge_id}")
        assert response.status_code == 404
    finally:
        await redis.delete(key)


@pytest.mark.asyncio
async def test_email_and_mixed_provider_reset_diagnostics_fail_closed() -> None:
    redis = get_redis()
    email_challenge_id = secrets.token_urlsafe(32)
    reset_challenge_id = secrets.token_urlsafe(32)
    await _store_challenge(
        redis,
        challenge_id=email_challenge_id,
        purpose="registration_email",
        target="customer@example.test",
        code=EMAIL_CODE,
        delivery_channel="email",
    )
    await _store_challenge(
        redis,
        challenge_id=reset_challenge_id,
        purpose="password_reset",
        target=uuid4().hex,
        code=SMS_CODE,
        delivery_channel="sms",
    )
    try:
        local_app = diagnostics_app(development_settings(email_provider="smtp"), redis)
        async with AsyncClient(
            transport=ASGITransport(app=local_app), base_url="http://test"
        ) as client:
            email_response = await client.get(f"/api/v1/dev/auth/challenges/{email_challenge_id}")
            reset_response = await client.get(f"/api/v1/dev/auth/challenges/{reset_challenge_id}")
        assert email_response.status_code == reset_response.status_code == 404
    finally:
        await redis.delete(
            _opaque_key("challenge", email_challenge_id),
            _opaque_key("challenge", reset_challenge_id),
        )


@pytest.mark.asyncio
async def test_phone_challenge_ids_are_returned_and_dev_route_is_absent_in_test() -> None:
    redis = get_redis()
    phone = f"+37529{2_000_000 + uuid4().int % 8_000_000:07d}"
    response: object | None = None
    challenge_id: str | None = None
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            requested = await client.post(
                "/api/v1/auth/registration/phone/request-code",
                json={"phone": phone},
            )
            assert requested.status_code == 202
            challenge_id = requested.json()["challenge_id"]
            assert len(challenge_id) >= 32
            response = await client.get(f"/api/v1/dev/auth/challenges/{challenge_id}")
        assert response.status_code == 404  # type: ignore[union-attr]
    finally:
        keys = [
            _target_key("cooldown", "registration_phone", phone),
            _target_key("requests", "registration_phone", phone),
            _target_key("pointer", "registration_phone", phone),
        ]
        if challenge_id is not None:
            keys.append(_opaque_key("challenge", challenge_id))
        await redis.delete(*keys)
