from fastapi import Request

from app.core.config import Settings
from app.core.rate_limit import _bucket, _client_ip


def make_request(peer: str, forwarded_for: str | None = None) -> Request:
    headers = []
    if forwarded_for is not None:
        headers.append((b"x-forwarded-for", forwarded_for.encode()))
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/auth/request-code",
            "headers": headers,
            "client": (peer, 1234),
            "scheme": "http",
            "server": ("localhost", 8000),
        }
    )


def test_sensitive_bucket_covers_auth_and_reservation_actions() -> None:
    assert _bucket("POST", "/api/v1/auth/request-code") == "phone-login-otp"
    assert _bucket("POST", "/api/v1/stations/123/reservations") == "reservation-create"
    assert _bucket("GET", "/api/v1/auth/request-code") is None


def test_forwarded_client_ip_is_used_only_from_configured_proxy() -> None:
    settings = Settings(
        secret_key="local-development-secret-that-is-at-least-32-characters",
        fake_payment_webhook_secret="local-fake-webhook-secret",
        trusted_proxy_ips="10.0.0.10",
    )
    assert _client_ip(make_request("10.0.0.10", "198.51.100.10, 10.0.0.10"), settings) == (
        "198.51.100.10"
    )
    assert _client_ip(make_request("198.51.100.20", "203.0.113.10"), settings) == ("198.51.100.20")
