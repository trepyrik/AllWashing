from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter

import structlog
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.config import AppEnvironment, ensure_deployment_startup_ready, get_settings
from app.core.correlation import normalize_or_create_request_id, reset_request_id, set_request_id
from app.core.database import engine
from app.core.errors import DomainError
from app.core.logging import configure_logging
from app.core.metrics import metrics
from app.core.rate_limit import SensitiveRequestRateLimitMiddleware
from app.core.redis_client import close_redis
from app.integrations.payment_provider.factory import ensure_payment_startup_ready
from app.integrations.sms.factory import ensure_sms_startup_ready
from app.modules.auth.dev_router import router as auth_dev_router
from app.modules.auth.router import router as auth_router
from app.modules.car_washes.router import router as car_washes_router
from app.modules.equipment.gateway_router import router as equipment_gateway_router
from app.modules.health.router import router as health_router
from app.modules.owner.router import admin_router as owner_admin_router
from app.modules.owner.router import router as owner_router
from app.modules.payment_accounts.router import admin_router as payment_account_admin_router
from app.modules.payment_accounts.router import owner_router as payment_account_owner_router
from app.modules.payment_methods.router import router as payment_methods_router
from app.modules.payments.dev_router import router as payment_dev_router
from app.modules.payments.refund_router import router as payment_refund_admin_router
from app.modules.payments.router import router as payments_router
from app.modules.payments.webhook_router import router as payment_webhook_router
from app.modules.reservations.router import router as reservations_router
from app.modules.subscriptions.admin_router import router as subscription_admin_router
from app.modules.subscriptions.router import router as subscriptions_router
from app.modules.users.router import router as users_router
from app.modules.wash_sessions.router import router as wash_sessions_router

configure_logging()
logger = structlog.get_logger()
settings = get_settings()


class RequestCorrelationMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        started_at = perf_counter()
        request_id = normalize_or_create_request_id(request.headers.get("X-Request-ID"))
        token = set_request_id(request_id)
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=()"
            if settings.is_deployment_environment:
                response.headers["Strict-Transport-Security"] = (
                    "max-age=31536000; includeSubDomains"
                )
            logger.info(
                "http_request",
                method=request.method,
                route=request.url.path,
                status_code=response.status_code,
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
            )
            metrics.observe_request(
                route=request.url.path,
                status_code=response.status_code,
                duration_seconds=perf_counter() - started_at,
            )
            return response
        except Exception:
            logger.exception(
                "http_request_failed",
                method=request.method,
                route=request.url.path,
                status_code=500,
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
            )
            metrics.observe_request(
                route=request.url.path,
                status_code=500,
                duration_seconds=perf_counter() - started_at,
            )
            raise
        finally:
            structlog.contextvars.clear_contextvars()
            reset_request_id(token)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    ensure_deployment_startup_ready(settings)
    ensure_payment_startup_ready(settings)
    ensure_sms_startup_ready(settings)
    logger.info("application_started", environment=settings.env.value)
    yield
    await close_redis()
    await engine.dispose()
    logger.info("application_stopped")


app = FastAPI(
    title=settings.app_name,
    version=settings.build_version,
    lifespan=lifespan,
)
app.add_middleware(SensitiveRequestRateLimitMiddleware)
app.add_middleware(RequestCorrelationMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(DomainError)
async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
    )


@app.exception_handler(HTTPException)
async def http_error_handler(_: Request, exc: HTTPException) -> JSONResponse:
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": f"http_{exc.status_code}", "message": message}},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, __: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "validation_error", "message": "Request validation failed"}},
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled_api_error", error_type=type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "internal_error", "message": "Internal server error"}},
    )


app.include_router(health_router)
app.include_router(equipment_gateway_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
if settings.env == AppEnvironment.DEVELOPMENT and settings.dev_auth_diagnostics:
    app.include_router(auth_dev_router, prefix="/api/v1")
app.include_router(users_router, prefix="/api/v1")
app.include_router(car_washes_router, prefix="/api/v1")
app.include_router(owner_router, prefix="/api/v1")
app.include_router(owner_admin_router, prefix="/api/v1")
app.include_router(payment_account_admin_router, prefix="/api/v1")
app.include_router(payment_account_owner_router, prefix="/api/v1")
app.include_router(payment_methods_router, prefix="/api/v1")
app.include_router(payment_webhook_router, prefix="/api/v1")
app.include_router(payment_refund_admin_router, prefix="/api/v1")
if settings.env in {AppEnvironment.DEVELOPMENT, AppEnvironment.TEST}:
    app.include_router(payment_dev_router, prefix="/api/v1")
app.include_router(payments_router, prefix="/api/v1")
app.include_router(reservations_router, prefix="/api/v1")
app.include_router(subscriptions_router, prefix="/api/v1")
app.include_router(subscription_admin_router, prefix="/api/v1")
app.include_router(wash_sessions_router, prefix="/api/v1")
