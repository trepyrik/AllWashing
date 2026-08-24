from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_roles
from app.core.database import get_db
from app.modules.subscriptions.models import SubscriptionPlan, SubscriptionPlanCarWash
from app.modules.subscriptions.schemas import (
    SubscriptionPlanAssignmentUpdate,
    SubscriptionPlanResponse,
    SubscriptionPlanUpdate,
)
from app.modules.subscriptions.service import catalog, replace_assignments, update_plan
from app.modules.users.models import User, UserRole

router = APIRouter(prefix="/admin/subscriptions", tags=["admin-subscriptions"])
Db = Annotated[AsyncSession, Depends(get_db)]
PlatformUser = Annotated[
    User, Depends(require_roles(UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN))
]


@router.get("/plans", response_model=list[SubscriptionPlanResponse])
async def list_admin_plans(db: Db, _: PlatformUser) -> list[SubscriptionPlanResponse]:
    return await catalog(db, None)


@router.patch("/plans/{plan_id}", response_model=SubscriptionPlanResponse)
async def patch_plan(
    plan_id: UUID, payload: SubscriptionPlanUpdate, db: Db, user: PlatformUser
) -> SubscriptionPlanResponse:
    await update_plan(db, plan_id=plan_id, payload=payload, actor_user_id=user.id)
    items = await catalog(db, None)
    return next(item for item in items if item.id == plan_id)


@router.get("/plans/{plan_id}/car-washes", response_model=list[UUID])
async def list_assignments(plan_id: UUID, db: Db, _: PlatformUser) -> list[UUID]:
    if await db.get(SubscriptionPlan, plan_id) is None:
        return []
    return list(
        (
            await db.scalars(
                select(SubscriptionPlanCarWash.car_wash_id)
                .where(SubscriptionPlanCarWash.plan_id == plan_id)
                .order_by(SubscriptionPlanCarWash.car_wash_id)
            )
        ).all()
    )


@router.put("/plans/{plan_id}/car-washes", status_code=204)
async def put_assignments(
    plan_id: UUID,
    payload: SubscriptionPlanAssignmentUpdate,
    db: Db,
    user: PlatformUser,
) -> None:
    await replace_assignments(db, plan_id=plan_id, payload=payload, actor_user_id=user.id)
