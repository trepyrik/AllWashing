from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user, get_optional_current_user
from app.modules.payments.schemas import IDEMPOTENCY_KEY_PATTERN
from app.modules.subscriptions.schemas import (
    CurrentSubscriptionResponse,
    SubscriptionPlanResponse,
    SubscriptionPurchaseCreate,
    SubscriptionPurchaseResponse,
)
from app.modules.subscriptions.service import (
    catalog,
    create_purchase,
    current_subscription,
    get_purchase,
)
from app.modules.users.models import User

router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])
Db = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
OptionalUser = Annotated[User | None, Depends(get_optional_current_user)]


@router.get("/plans", response_model=list[SubscriptionPlanResponse])
async def list_plans(db: Db, user: OptionalUser) -> list[SubscriptionPlanResponse]:
    return await catalog(db, user.id if user else None)


@router.get("/me", response_model=CurrentSubscriptionResponse)
async def read_current(db: Db, user: CurrentUser) -> CurrentSubscriptionResponse:
    return await current_subscription(db, user.id)


@router.post("/purchases", response_model=SubscriptionPurchaseResponse, status_code=201)
async def purchase(
    payload: SubscriptionPurchaseCreate,
    db: Db,
    user: CurrentUser,
    idempotency_key: Annotated[
        str,
        Header(
            alias="Idempotency-Key",
            min_length=8,
            max_length=128,
            pattern=IDEMPOTENCY_KEY_PATTERN,
        ),
    ],
) -> SubscriptionPurchaseResponse:
    return await create_purchase(
        db,
        user=user,
        plan_id=payload.plan_id,
        idempotency_key=idempotency_key,
    )


@router.get("/purchases/{order_id}", response_model=SubscriptionPurchaseResponse)
async def read_purchase(order_id: UUID, db: Db, user: CurrentUser) -> SubscriptionPurchaseResponse:
    return await get_purchase(db, user=user, order_id=order_id)
