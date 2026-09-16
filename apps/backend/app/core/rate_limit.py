from __future__ import annotations

from ipaddress import ip_address

from fastapi import Request
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.config import Settings, get_settings
from app.core.logging import logger
from app.core.redis_client import get_redis


def _client_ip(request: Request, settings: Settings) -> str:
    peer = request.client.host if request.client else "unknown"
    if peer not in settings.trusted_proxy_ip_list:
        return peer
    forwarded = request.headers.get("X-Forwarded-For", "")
    for candidate in reversed([item.strip() for item in forwarded.split(",") if item.strip()]):
        try:
            parsed = ip_address(candidate)
        except ValueError:
            continue
        if str(parsed) not in settings.trusted_proxy_ip_list:
            return str(parsed)
    return peer


def _bucket(method: str, path: str) -> str | None:
    if method != "POST":
        return None
    exact = {
        "/api/v1/auth/request-code": "phone-login-otp",
        "/api/v1/auth/registration/phone/request-code": "registration-otp",
        "/api/v1/auth/password/reset/request": "password-reset",
        "/api/v1/auth/login/password": "password-login",
        "/api/v1/auth/refresh": "refresh-token",
        "/api/v1/payments": "payment-create",
        "/api/v1/subscriptions/purchases": "subscription-purchase",
    }
    if path in exact:
        return exact[path]
    if path == "/api/v1/users/me/phone/request-change":
        return "phone-change"
    if path.startswith("/api/v1/stations/") and path.endswith("/reservations"):
        return "reservation-create"
    if path.startswith("/api/v1/owner/") or path.startswith("/api/v1/admin/"):
        return "privileged-action"
    return None


class SensitiveRequestRateLimitMiddleware(BaseHTTPMiddleware):
    """Redis-backed limits for abuse-prone endpoints in staging/production only."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()
        bucket = _bucket(request.method, request.url.path)
        if not settings.is_deployment_environment or bucket is None:
            return await call_next(request)

        key = f"rate-limit:{bucket}:{_client_ip(request, settings)}"
        try:
            redis = get_redis()
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, settings.rate_limit_window_seconds)
            if count > settings.rate_limit_max_requests:
                retry_after = max(1, await redis.ttl(key))
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": {
                            "code": "rate_limited",
                            "message": "Too many requests. Try again later.",
                        }
                    },
                    headers={"Retry-After": str(retry_after)},
                )
        except RedisError:
            logger.exception("rate_limit_backend_unavailable", bucket=bucket)
            return JSONResponse(
                status_code=503,
                content={
                    "error": {
                        "code": "rate_limit_unavailable",
                        "message": "Request protection is temporarily unavailable",
                    }
                },
            )
        return await call_next(request)
