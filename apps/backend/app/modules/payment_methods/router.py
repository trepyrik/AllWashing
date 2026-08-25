from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.modules.payment_methods.schemas import (
    CardLinkResponse,
    PaymentMethodCapabilityResponse,
    SavedPaymentMethodResponse,
)
from app.modules.payment_methods.service import (
    SAVED_CARD_UNAVAILABLE,
    capability,
    list_payment_methods,
    set_default_method,
    unlink_method,
)
from app.modules.users.models import User

router = APIRouter(prefix="/payment-methods", tags=["payment-methods"])
Db = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/capability", response_model=PaymentMethodCapabilityResponse)
async def read_capability(user: CurrentUser) -> dict[str, object]:
    del user
    return capability()


@router.get("", response_model=list[SavedPaymentMethodResponse])
async def read_methods(db: Db, user: CurrentUser) -> list[SavedPaymentMethodResponse]:
    methods = await list_payment_methods(db, user=user)
    return [SavedPaymentMethodResponse.model_validate(method) for method in methods]


@router.post("/link", response_model=CardLinkResponse)
async def begin_card_link(user: CurrentUser) -> CardLinkResponse:
    del user
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=SAVED_CARD_UNAVAILABLE,
    )


@router.put("/{payment_method_id}/default", response_model=SavedPaymentMethodResponse)
async def make_default(
    payment_method_id: UUID, db: Db, user: CurrentUser
) -> SavedPaymentMethodResponse:
    method = await set_default_method(db, user=user, payment_method_id=payment_method_id)
    return SavedPaymentMethodResponse.model_validate(method)


@router.delete("/{payment_method_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink(payment_method_id: UUID, db: Db, user: CurrentUser) -> Response:
    await unlink_method(db, user=user, payment_method_id=payment_method_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
