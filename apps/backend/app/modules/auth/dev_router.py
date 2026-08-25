from typing import Annotated

from fastapi import APIRouter, Depends, Path
from redis.asyncio import Redis

from app.core.config import Settings, get_settings
from app.core.redis_client import provide_redis
from app.modules.auth.schemas import DevelopmentAuthChallengeResponse
from app.modules.auth.service import get_development_challenge

router = APIRouter(
    prefix="/dev/auth/challenges",
    tags=["development-only authentication"],
)
RedisDependency = Annotated[Redis, Depends(provide_redis)]
SettingsDependency = Annotated[Settings, Depends(get_settings)]
ChallengeId = Annotated[str, Path(min_length=32, max_length=128)]


@router.get("/{challenge_id}", response_model=DevelopmentAuthChallengeResponse)
async def challenge_diagnostics(
    challenge_id: ChallengeId,
    redis: RedisDependency,
    settings: SettingsDependency,
) -> DevelopmentAuthChallengeResponse:
    code, expires_in_seconds = await get_development_challenge(
        redis,
        challenge_id=challenge_id,
        settings=settings,
    )
    return DevelopmentAuthChallengeResponse(
        code=code,
        expires_in_seconds=expires_in_seconds,
    )
