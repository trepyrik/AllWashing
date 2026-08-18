import asyncio

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import text

from app.core.database import SessionFactory
from app.core.redis_client import get_redis
from app.integrations.payment_provider.factory import payment_configuration_readiness

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "allwashing-backend"}


@router.get("/ready")
async def ready() -> dict[str, str]:
    payment_ready, payment_error = payment_configuration_readiness()
    if not payment_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=payment_error,
        )
    try:
        async with asyncio.timeout(3):
            async with SessionFactory() as session:
                await session.execute(text("SELECT 1"))
            await get_redis().ping()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dependencies are unavailable",
        ) from exc
    return {
        "status": "ready",
        "database": "ok",
        "redis": "ok",
        "payment_provider": "configured",
    }
