import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app

SECRET_KEY = "cors-test-secret-that-is-at-least-32-characters"  # gitleaks:allow


@pytest.mark.parametrize(
    "origin",
    ["http://localhost:9191", "http://127.0.0.1:9191"],
)
def test_flutter_web_origin_passes_auth_preflight(origin: str) -> None:
    with TestClient(app) as client:
        response = client.options(
            "/api/v1/auth/request-code",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": ("authorization,content-type,idempotency-key"),
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"


def test_unapproved_origin_fails_auth_preflight() -> None:
    with TestClient(app) as client:
        response = client.options(
            "/api/v1/auth/request-code",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_local_origins_are_not_implicitly_enabled_in_production() -> None:
    settings = Settings(
        secret_key=SECRET_KEY,
        env="production",
        cors_origins="",
        payment_provider="future-acquirer",
        payment_provider_mode="production",
        allow_fake_payment_provider=False,
        payment_return_base_url="https://app.example.test/payments/return",
        payment_webhook_base_url="https://api.example.test/payments/webhooks",
        payment_provider_api_key="test-provider-api-key",
        payment_provider_webhook_secret="test-provider-webhook-secret",
    )

    with pytest.raises(ValueError, match="CORS origins must be configured"):
        _ = settings.cors_origin_list


def test_production_cors_rejects_local_and_wildcard_origins() -> None:
    base_settings = {
        "secret_key": SECRET_KEY,
        "env": "production",
        "payment_provider": "future-acquirer",
        "payment_provider_mode": "production",
        "allow_fake_payment_provider": False,
        "payment_return_base_url": "https://app.example.test/payments/return",
        "payment_webhook_base_url": "https://api.example.test/payments/webhooks",
        "payment_provider_api_key": "test-provider-api-key",
        "payment_provider_webhook_secret": "test-provider-webhook-secret",
    }

    local = Settings(**base_settings, cors_origins="http://localhost:9191")
    wildcard = Settings(**base_settings, cors_origins="*")

    with pytest.raises(ValueError, match="non-local HTTPS"):
        _ = local.cors_origin_list
    with pytest.raises(ValueError, match="Wildcard"):
        _ = wildcard.cors_origin_list
