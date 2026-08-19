from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_roles
from app.core.database import get_db
from app.core.errors import ConflictError
from app.modules.payments.refund_service import (
    cancel_refund,
    create_full_refund,
    get_refund,
    list_refunds,
)
from app.modules.payments.schemas import IDEMPOTENCY_KEY_PATTERN, RefundCreate, RefundResponse
from app.modules.users.models import User, UserRole

router = APIRouter(prefix="/admin", tags=["admin-refunds"])
Db = Annotated[AsyncSession, Depends(get_db)]
RefundAdmin = Annotated[
    User,
    Depends(require_roles(UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN)),
]


def _response(refund: object) -> RefundResponse:
    return RefundResponse.model_validate(refund)


@router.post(
    "/payments/{payment_id}/refunds",
    response_model=RefundResponse,
    status_code=201,
)
async def create(
    payment_id: UUID,
    payload: RefundCreate,
    db: Db,
    admin: RefundAdmin,
    idempotency_key: Annotated[
        str,
        Header(
            alias="Idempotency-Key",
            min_length=8,
            max_length=128,
            pattern=IDEMPOTENCY_KEY_PATTERN,
        ),
    ],
) -> RefundResponse:
    try:
        refund = await create_full_refund(
            db,
            payment_id=payment_id,
            actor=admin,
            payload=payload,
            idempotency_key=idempotency_key,
        )
    except IntegrityError as exc:
        await db.rollback()
        raise ConflictError("refund_conflict", "A refund workflow already exists") from exc
    return _response(refund)


@router.get("/payments/{payment_id}/refunds", response_model=list[RefundResponse])
async def list_for_payment(
    payment_id: UUID,
    db: Db,
    _: RefundAdmin,
) -> list[RefundResponse]:
    return [_response(refund) for refund in await list_refunds(db, payment_id=payment_id)]


@router.get("/refunds/{refund_id}", response_model=RefundResponse)
async def read(refund_id: UUID, db: Db, _: RefundAdmin) -> RefundResponse:
    return _response(await get_refund(db, refund_id=refund_id))


@router.post("/refunds/{refund_id}/cancel", response_model=RefundResponse)
async def cancel(refund_id: UUID, db: Db, admin: RefundAdmin) -> RefundResponse:
    return _response(await cancel_refund(db, refund_id=refund_id, actor=admin))
