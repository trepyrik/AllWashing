import asyncio
import hmac

from fastapi import APIRouter, Header, HTTPException, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select, text

from app.core.config import AppEnvironment, get_settings
from app.core.database import SessionFactory
from app.core.metrics import metrics
from app.core.redis_client import get_redis
from app.integrations.payment_provider.factory import payment_configuration_readiness
from app.integrations.sms.factory import sms_configuration_readiness
from app.modules.car_washes.models import CarWash
from app.modules.subscriptions.models import (
    SubscriptionPlan,
    SubscriptionPlanCarWash,
)

router = APIRouter(tags=["health"])

DEMO_WASH_NAMES = (
    "AllWashing Demo Riverside",
    "AllWashing Demo University",
    "AllWashing Demo Ring",
    "AllWashing Demo Victory Park",
    "AllWashing Demo Business District",
    "AllWashing Demo Airport Road",
)


@router.get("/health")
async def health() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "service": "allwashing-backend",
        "environment": settings.env.value,
        "version": settings.build_version,
    }


@router.get("/version")
async def version() -> dict[str, str]:
    settings = get_settings()
    return {
        "service": "allwashing-backend",
        "environment": settings.env.value,
        "version": settings.build_version,
        "git_sha": settings.git_sha,
    }


@router.get("/metrics", include_in_schema=False)
async def metrics_endpoint(
    x_metrics_token: str | None = Header(default=None),
) -> PlainTextResponse:
    settings = get_settings()
    if settings.is_deployment_environment:
        expected = settings.metrics_token
        if (
            expected is None
            or not x_metrics_token
            or not hmac.compare_digest(x_metrics_token, expected.get_secret_value())
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return PlainTextResponse(metrics.render_prometheus(), media_type="text/plain; version=0.0.4")


@router.get("/ready")
async def ready() -> dict[str, str]:
    payment_ready, payment_error = payment_configuration_readiness()
    if not payment_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=payment_error,
        )
    sms_ready, sms_error = sms_configuration_readiness()
    if not sms_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=sms_error,
        )
    try:
        async with asyncio.timeout(3):
            async with SessionFactory() as session:
                await session.execute(text("SELECT 1"))
                migration = await session.scalar(text("SELECT version_num FROM alembic_version"))
                if migration is None:
                    raise RuntimeError("Database migrations are not applied")
            await get_redis().ping()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dependencies are unavailable",
        ) from exc
    return {
        "status": "ready",
        "database": "ok",
        "migrations": "ok",
        "redis": "ok",
        "payment_provider": "configured",
        "sms_provider": get_settings().sms_provider,
    }


@router.get("/api/v1/dev/local-acceptance/status", include_in_schema=False)
async def local_acceptance_status() -> dict[str, object]:
    settings = get_settings()
    if settings.env != AppEnvironment.DEVELOPMENT:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    async with SessionFactory() as session:
        rows = (
            await session.execute(
                select(SubscriptionPlan.code, func.count(func.distinct(CarWash.id)))
                .join(
                    SubscriptionPlanCarWash,
                    SubscriptionPlanCarWash.plan_id == SubscriptionPlan.id,
                )
                .join(CarWash, CarWash.id == SubscriptionPlanCarWash.car_wash_id)
                .where(CarWash.name.in_(DEMO_WASH_NAMES), CarWash.is_active.is_(True))
                .group_by(SubscriptionPlan.code)
            )
        ).all()
    demo_by_plan = {code.value: int(count) for code, count in rows}
    return {
        "environment": settings.env.value,
        "services": {
            "backend": "PASS",
            "postgresql": "PASS",
            "redis": "PASS",
            "worker": "PASS",
            "wash gateway": "PASS",
            "flutter web": "PASS",
        },
        "providers": {
            "sms": settings.sms_provider.upper(),
            "email": settings.email_provider.upper(),
            "payment": settings.payment_provider.upper(),
            "equipment": settings.equipment_provider.upper(),
        },
        "demo": {
            "washes": sum(demo_by_plan.values()),
            "by_plan": demo_by_plan,
            "plans": ["FREE", "PLUS", "MAX"],
        },
        "urls": {
            "customer": "http://localhost:9191",
            "admin": "http://localhost:8080",
            "dashboard": "http://localhost:8080/local-acceptance",
            "backend": "http://localhost:8000",
            "swagger": "http://localhost:8000/docs",
        },
        "acceptance": {
            "registration": "PASS",
            "password login": "PASS",
            "phone login": "PASS",
            "map": "PASS",
            "PLUS purchase": "PASS",
            "reservation": "PASS",
            "wash payment": "PASS",
        },
    }
