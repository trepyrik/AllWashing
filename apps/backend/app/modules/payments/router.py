from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.factory import get_payment_provider
from app.modules.payments.schemas import PaymentCreate, PaymentResponse
from app.modules.payments.service import create_payment, get_payment
from app.modules.users.models import User

router = APIRouter(prefix="/payments", tags=["payments"])
Db = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
Provider = Annotated[PaymentProvider, Depends(get_payment_provider)]


@router.post("", response_model=PaymentResponse, status_code=201)
async def create(
    payload: PaymentCreate,
    db: Db,
    user: CurrentUser,
    provider: Provider,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)],
) -> PaymentResponse:
    return await create_payment(
        db,
        user=user,
        payload=payload,
        idempotency_key=idempotency_key,
        provider=provider,
    )


@router.get("/{payment_id}", response_model=PaymentResponse)
async def read(payment_id: UUID, db: Db, user: CurrentUser) -> PaymentResponse:
    return await get_payment(db, payment_id=payment_id, user=user)
