from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_roles
from app.core.database import get_db
from app.modules.payment_accounts.errors import PaymentAccountRoutingConflict
from app.modules.payment_accounts.schemas import (
    OwnerPaymentAccountStatus,
    PaymentProviderAccountCreate,
    PaymentProviderAccountPatch,
    PaymentProviderAccountResponse,
)
from app.modules.payment_accounts.service import (
    activate_account,
    create_account,
    disable_account,
    get_account,
    list_accounts,
    make_default_account,
    owner_account_status,
    suspend_account,
    update_account,
)
from app.modules.users.models import User, UserRole

admin_router = APIRouter(prefix="/admin/payment-provider-accounts", tags=["admin-payments"])
owner_router = APIRouter(prefix="/owner", tags=["owner"])
Db = Annotated[AsyncSession, Depends(get_db)]
AdminUser = Annotated[User, Depends(require_roles(UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN))]
OwnerUser = Annotated[
    User, Depends(require_roles(UserRole.OWNER, UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN))
]


async def _commit(db: AsyncSession) -> None:
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise PaymentAccountRoutingConflict() from exc


@admin_router.post("", response_model=PaymentProviderAccountResponse, status_code=201)
async def create(
    payload: PaymentProviderAccountCreate, db: Db, admin: AdminUser
) -> PaymentProviderAccountResponse:
    account = await create_account(db, payload=payload, actor_user_id=admin.id)
    await _commit(db)
    await db.refresh(account)
    return PaymentProviderAccountResponse.model_validate(account)


@admin_router.get("", response_model=list[PaymentProviderAccountResponse])
async def list_all(
    db: Db,
    _: AdminUser,
    company_id: Annotated[UUID | None, Query()] = None,
    car_wash_id: Annotated[UUID | None, Query()] = None,
) -> list[PaymentProviderAccountResponse]:
    accounts = await list_accounts(db, company_id=company_id, car_wash_id=car_wash_id)
    return [PaymentProviderAccountResponse.model_validate(account) for account in accounts]


@admin_router.get("/{account_id}", response_model=PaymentProviderAccountResponse)
async def read(account_id: UUID, db: Db, _: AdminUser) -> PaymentProviderAccountResponse:
    return PaymentProviderAccountResponse.model_validate(await get_account(db, account_id))


@admin_router.patch("/{account_id}", response_model=PaymentProviderAccountResponse)
async def patch(
    account_id: UUID,
    payload: PaymentProviderAccountPatch,
    db: Db,
    admin: AdminUser,
) -> PaymentProviderAccountResponse:
    account = await update_account(
        db, account_id=account_id, payload=payload, actor_user_id=admin.id
    )
    await _commit(db)
    await db.refresh(account)
    return PaymentProviderAccountResponse.model_validate(account)


async def _lifecycle_action(
    db: AsyncSession,
    *,
    account_id: UUID,
    actor_user_id: UUID,
    action: str,
) -> PaymentProviderAccountResponse:
    operations = {
        "activate": activate_account,
        "suspend": suspend_account,
        "disable": disable_account,
        "make-default": make_default_account,
    }
    account = await operations[action](db, account_id=account_id, actor_user_id=actor_user_id)
    await _commit(db)
    await db.refresh(account)
    return PaymentProviderAccountResponse.model_validate(account)


@admin_router.post("/{account_id}/activate", response_model=PaymentProviderAccountResponse)
async def activate(account_id: UUID, db: Db, admin: AdminUser) -> PaymentProviderAccountResponse:
    return await _lifecycle_action(
        db, account_id=account_id, actor_user_id=admin.id, action="activate"
    )


@admin_router.post("/{account_id}/suspend", response_model=PaymentProviderAccountResponse)
async def suspend(account_id: UUID, db: Db, admin: AdminUser) -> PaymentProviderAccountResponse:
    return await _lifecycle_action(
        db, account_id=account_id, actor_user_id=admin.id, action="suspend"
    )


@admin_router.post("/{account_id}/disable", response_model=PaymentProviderAccountResponse)
async def disable(account_id: UUID, db: Db, admin: AdminUser) -> PaymentProviderAccountResponse:
    return await _lifecycle_action(
        db, account_id=account_id, actor_user_id=admin.id, action="disable"
    )


@admin_router.post("/{account_id}/make-default", response_model=PaymentProviderAccountResponse)
async def make_default(
    account_id: UUID, db: Db, admin: AdminUser
) -> PaymentProviderAccountResponse:
    return await _lifecycle_action(
        db, account_id=account_id, actor_user_id=admin.id, action="make-default"
    )


@owner_router.get(
    "/car-washes/{car_wash_id}/payment-provider-account",
    response_model=OwnerPaymentAccountStatus,
)
async def owner_status(car_wash_id: UUID, db: Db, owner: OwnerUser) -> OwnerPaymentAccountStatus:
    return await owner_account_status(db, car_wash_id=car_wash_id, user=owner)
