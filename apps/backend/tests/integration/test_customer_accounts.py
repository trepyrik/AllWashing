from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.database import SessionFactory
from app.core.redis_client import get_redis
from app.core.secrets import protect_payment_method_token
from app.main import app
from app.modules.auth.service import _target_key
from app.modules.car_washes.models import Company, CompanyStatus
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payment_methods.models import SavedPaymentMethod, SavedPaymentMethodStatus
from app.modules.users.models import User

pytestmark = pytest.mark.integration


def unique_phone() -> str:
    return f"+37529{2_000_000 + uuid4().int % 8_000_000:07d}"


def unique_username() -> str:
    return f"user_{uuid4().hex[:12]}"


def unique_email() -> str:
    return f"customer-{uuid4().hex[:12]}@example.com"


async def register(
    client: AsyncClient,
    *,
    phone: str | None = None,
    email: str | None = None,
    username: str | None = None,
    password: str = "correct horse battery staple",
) -> tuple[dict[str, str], dict[str, str]]:
    phone = phone or unique_phone()
    email = email or unique_email()
    username = username or unique_username()
    sms_code = get_settings().auth_dev_code
    email_code = get_settings().email_dev_code
    assert sms_code and email_code
    requested = await client.post(
        "/api/v1/auth/registration/phone/request-code", json={"phone": phone}
    )
    assert requested.status_code == 202
    verified_phone = await client.post(
        "/api/v1/auth/registration/phone/verify",
        json={"phone": phone, "code": sms_code},
    )
    assert verified_phone.status_code == 200
    registration_token = verified_phone.json()["registration_token"]
    requested_email = await client.post(
        "/api/v1/auth/registration/email/request-verification",
        json={"registration_token": registration_token, "email": email},
    )
    assert requested_email.status_code == 202
    verified_email = await client.post(
        "/api/v1/auth/registration/email/verify",
        json={
            "registration_token": registration_token,
            "challenge_id": requested_email.json()["challenge_id"],
            "code": email_code,
        },
    )
    assert verified_email.status_code == 204
    completed = await client.post(
        "/api/v1/auth/register",
        json={
            "registration_token": registration_token,
            "username": username,
            "password": password,
            "first_name": "Иван",
            "last_name": "Иванов",
            "terms_accepted": True,
        },
    )
    assert completed.status_code == 201
    identity = {"phone": phone, "email": email, "username": username, "password": password}
    return completed.json(), identity


def auth_headers(tokens: dict[str, str]) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


@pytest.mark.asyncio
async def test_registration_requires_phone_and_email_proofs_and_returns_free() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        phone = unique_phone()
        code = get_settings().auth_dev_code
        assert code
        await client.post("/api/v1/auth/registration/phone/request-code", json={"phone": phone})
        phone_proof = await client.post(
            "/api/v1/auth/registration/phone/verify", json={"phone": phone, "code": code}
        )
        rejected = await client.post(
            "/api/v1/auth/register",
            json={
                "registration_token": phone_proof.json()["registration_token"],
                "username": unique_username(),
                "password": "correct horse battery staple",
                "first_name": "A",
                "last_name": "B",
                "terms_accepted": True,
            },
        )
        assert rejected.status_code == 401
        tokens, identity = await register(client)
        profile = await client.get("/api/v1/users/me", headers=auth_headers(tokens))
        subscription = await client.get("/api/v1/subscriptions/me", headers=auth_headers(tokens))
    assert profile.status_code == 200
    body = profile.json()
    assert body["phone"] == identity["phone"]
    assert body["email"] == identity["email"]
    assert body["username"] == identity["username"]
    assert body["phone_verified_at"] and body["email_verified_at"]
    assert "password_hash" not in body
    assert subscription.status_code == 200
    assert subscription.json()["code"] == "FREE"


@pytest.mark.asyncio
async def test_registration_uniqueness_and_case_insensitive_username() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        _, first = await register(client)
        for overrides in (
            {"phone": first["phone"]},
            {"email": first["email"]},
            {"username": first["username"].upper()},
        ):
            phone = overrides.get("phone", unique_phone())
            email = overrides.get("email", unique_email())
            username = overrides.get("username", unique_username())
            sms = get_settings().auth_dev_code
            email_code = get_settings().email_dev_code
            assert sms and email_code
            await get_redis().delete(
                _target_key("cooldown", "registration_phone", phone),
                _target_key("cooldown", "registration_email", email),
            )
            await client.post("/api/v1/auth/registration/phone/request-code", json={"phone": phone})
            phone_result = await client.post(
                "/api/v1/auth/registration/phone/verify",
                json={"phone": phone, "code": sms},
            )
            token = phone_result.json()["registration_token"]
            email_result = await client.post(
                "/api/v1/auth/registration/email/request-verification",
                json={"registration_token": token, "email": email},
            )
            await client.post(
                "/api/v1/auth/registration/email/verify",
                json={
                    "registration_token": token,
                    "challenge_id": email_result.json()["challenge_id"],
                    "code": email_code,
                },
            )
            duplicate = await client.post(
                "/api/v1/auth/register",
                json={
                    "registration_token": token,
                    "username": username,
                    "password": "correct horse battery staple",
                    "first_name": "A",
                    "last_name": "B",
                    "terms_accepted": True,
                },
            )
            assert duplicate.status_code == 409


@pytest.mark.asyncio
async def test_password_login_is_generic_throttled_and_phone_otp_is_single_use() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        _, identity = await register(client)
        success = await client.post(
            "/api/v1/auth/login/password",
            json={"login": identity["username"].upper(), "password": identity["password"]},
        )
        wrong = await client.post(
            "/api/v1/auth/login/password",
            json={"login": identity["username"], "password": "wrong"},
        )
        missing_username = unique_username()
        missing = await client.post(
            "/api/v1/auth/login/password",
            json={"login": missing_username, "password": "wrong"},
        )
        assert success.status_code == 200
        assert wrong.status_code == missing.status_code == 401
        assert wrong.json()["error"]["message"] == missing.json()["error"]["message"]
        for _ in range(4):
            await client.post(
                "/api/v1/auth/login/password",
                json={"login": identity["username"], "password": "wrong"},
            )
        throttled = await client.post(
            "/api/v1/auth/login/password",
            json={"login": identity["username"], "password": identity["password"]},
        )
        assert throttled.status_code == 429
        await get_redis().delete(
            _target_key("password-failures-ip", "password_login", "127.0.0.1"),
            _target_key(
                "password-failures-account",
                "password_login",
                identity["username"].lower(),
            ),
            _target_key(
                "password-failures-account",
                "password_login",
                missing_username.lower(),
            ),
        )
        await client.post("/api/v1/auth/request-code", json={"phone": identity["phone"]})
        otp = {"phone": identity["phone"], "code": get_settings().auth_dev_code}
        assert (await client.post("/api/v1/auth/verify-code", json=otp)).status_code == 200
        assert (await client.post("/api/v1/auth/verify-code", json=otp)).status_code == 401


@pytest.mark.asyncio
async def test_password_reset_replay_and_password_change_revoke_old_sessions() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        tokens, identity = await register(client)
        requested = await client.post(
            "/api/v1/auth/password/reset/request", json={"identifier": identity["username"]}
        )
        verified = await client.post(
            "/api/v1/auth/password/reset/verify",
            json={
                "request_id": requested.json()["request_id"],
                "code": get_settings().email_dev_code,
            },
        )
        new_password = "new correct horse battery staple"
        completed = await client.post(
            "/api/v1/auth/password/reset/complete",
            json={"reset_token": verified.json()["reset_token"], "new_password": new_password},
        )
        replay = await client.post(
            "/api/v1/auth/password/reset/complete",
            json={"reset_token": verified.json()["reset_token"], "new_password": new_password},
        )
        old_session = await client.get("/api/v1/users/me", headers=auth_headers(tokens))
        old_login = await client.post(
            "/api/v1/auth/login/password",
            json={"login": identity["username"], "password": identity["password"]},
        )
        new_login = await client.post(
            "/api/v1/auth/login/password",
            json={"login": identity["username"], "password": new_password},
        )
        assert completed.status_code == 204
        assert replay.status_code == old_session.status_code == old_login.status_code == 401
        assert new_login.status_code == 200


@pytest.mark.asyncio
async def test_password_reset_uses_verified_phone_when_email_is_unverified() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        _, identity = await register(client)
        async with SessionFactory() as db:
            user = await db.scalar(select(User).where(User.phone == identity["phone"]))
            assert user is not None
            user.email_verified_at = None
            await db.commit()

        requested = await client.post(
            "/api/v1/auth/password/reset/request",
            json={"identifier": identity["phone"]},
        )
        verified = await client.post(
            "/api/v1/auth/password/reset/verify",
            json={
                "request_id": requested.json()["request_id"],
                "code": get_settings().auth_dev_code,
            },
        )

    assert requested.status_code == 202
    assert verified.status_code == 200
    assert verified.json()["reset_token"]


@pytest.mark.asyncio
async def test_profile_email_phone_and_password_changes_require_proofs() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        tokens, identity = await register(client)
        headers = auth_headers(tokens)
        patched = await client.patch(
            "/api/v1/users/me",
            headers=headers,
            json={"first_name": "Пётр", "last_name": "Петров"},
        )
        new_email = unique_email()
        email_request = await client.post(
            "/api/v1/users/me/email/request-change", headers=headers, json={"email": new_email}
        )
        before = await client.get("/api/v1/users/me", headers=headers)
        assert before.json()["email"] == identity["email"]
        email_verify = await client.post(
            "/api/v1/users/me/email/verify-change",
            headers=headers,
            json={
                "challenge_id": email_request.json()["challenge_id"],
                "code": get_settings().email_dev_code,
            },
        )
        new_phone = unique_phone()
        phone_request = await client.post(
            "/api/v1/users/me/phone/request-change", headers=headers, json={"phone": new_phone}
        )
        phone_verify = await client.post(
            "/api/v1/users/me/phone/verify-change",
            headers=headers,
            json={
                "challenge_id": phone_request.json()["challenge_id"],
                "code": get_settings().auth_dev_code,
            },
        )
        changed = await client.get("/api/v1/users/me", headers=headers)
        password_change = await client.post(
            "/api/v1/auth/password/change",
            headers=headers,
            json={
                "current_password": identity["password"],
                "new_password": "another correct horse battery staple",
            },
        )
        assert patched.status_code == 200
        assert email_verify.status_code == phone_verify.status_code == 204
        assert changed.json()["email"] == new_email
        assert changed.json()["phone"] == new_phone
        assert password_change.status_code == 200
        assert (await client.get("/api/v1/users/me", headers=headers)).status_code == 401
        assert (
            await client.get("/api/v1/users/me", headers=auth_headers(password_change.json()))
        ).status_code == 200


async def create_saved_methods(user_id: str) -> tuple[str, str]:
    async with SessionFactory() as db:
        company = Company(name=f"Cards {uuid4()}", status=CompanyStatus.ACTIVE)
        account = PaymentProviderAccount(
            company=company,
            provider="fake",
            provider_mode=PaymentProviderAccountMode.SANDBOX,
            external_merchant_id=f"merchant-{uuid4()}",
            credential_reference=f"fake/{uuid4()}",
            status=PaymentProviderAccountStatus.ACTIVE,
            is_default=True,
        )
        first = SavedPaymentMethod(
            user_id=UUID(user_id),
            provider="fake",
            provider_account=account,
            provider_token_ciphertext=protect_payment_method_token("provider-token-one"),
            brand="Mastercard",
            last4="4821",
        )
        second = SavedPaymentMethod(
            user_id=UUID(user_id),
            provider="fake",
            provider_account=account,
            provider_token_ciphertext=protect_payment_method_token("provider-token-two"),
            brand="Visa",
            last4="1108",
        )
        db.add_all([first, second])
        await db.commit()
        return str(first.id), str(second.id)


@pytest.mark.asyncio
async def test_saved_methods_are_masked_owned_defaulted_and_revoked() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        owner_tokens, _ = await register(client)
        other_tokens, _ = await register(client)
        owner_profile = await client.get("/api/v1/users/me", headers=auth_headers(owner_tokens))
        first_id, second_id = await create_saved_methods(owner_profile.json()["id"])
        capability_response = await client.get(
            "/api/v1/payment-methods/capability", headers=auth_headers(owner_tokens)
        )
        linked = await client.post(
            "/api/v1/payment-methods/link", headers=auth_headers(owner_tokens)
        )
        methods = await client.get("/api/v1/payment-methods", headers=auth_headers(owner_tokens))
        payload_text = methods.text
        assert capability_response.json()["status"] == "SAVED_CARD_UNAVAILABLE"
        assert linked.status_code == 409
        assert "provider-token" not in payload_text
        assert "ciphertext" not in payload_text
        assert {item["last4"] for item in methods.json()} == {"4821", "1108"}
        cross_user = await client.put(
            f"/api/v1/payment-methods/{first_id}/default",
            headers=auth_headers(other_tokens),
        )
        assert cross_user.status_code == 404
        assert (
            await client.put(
                f"/api/v1/payment-methods/{first_id}/default",
                headers=auth_headers(owner_tokens),
            )
        ).status_code == 200
        assert (
            await client.put(
                f"/api/v1/payment-methods/{second_id}/default",
                headers=auth_headers(owner_tokens),
            )
        ).status_code == 200
        assert (
            await client.delete(
                f"/api/v1/payment-methods/{second_id}",
                headers=auth_headers(owner_tokens),
            )
        ).status_code == 204
        assert (
            await client.put(
                f"/api/v1/payment-methods/{second_id}/default",
                headers=auth_headers(owner_tokens),
            )
        ).status_code == 404
    async with SessionFactory() as db:
        defaults = await db.scalar(
            select(func.count())
            .select_from(SavedPaymentMethod)
            .where(
                SavedPaymentMethod.user_id == owner_profile.json()["id"],
                SavedPaymentMethod.is_default.is_(True),
                SavedPaymentMethod.status == SavedPaymentMethodStatus.ACTIVE,
            )
        )
        assert defaults <= 1


def test_openapi_has_no_card_secret_inputs() -> None:
    schema = app.openapi()
    components = schema["components"]["schemas"]
    forbidden = {"pan", "card_number", "cvv", "cvc", "provider_token"}
    for component in components.values():
        properties = set(component.get("properties", {}))
        assert properties.isdisjoint(forbidden)
