from typing import cast
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.car_washes.models import CompanyUser, WashStation
from app.modules.payments.models import PaymentTransaction
from app.modules.users.models import User, UserRole


async def get_by_idempotency(
    db: AsyncSession, *, user_id: UUID, key: str
) -> PaymentTransaction | None:
    return cast(
        PaymentTransaction | None,
        await db.scalar(
            select(PaymentTransaction)
            .where(
                PaymentTransaction.user_id == user_id,
                PaymentTransaction.idempotency_key == key,
            )
            .options(
                selectinload(PaymentTransaction.station).selectinload(WashStation.car_wash),
                selectinload(PaymentTransaction.car_wash),
            )
        ),
    )


async def get_visible(
    db: AsyncSession, *, payment_id: UUID, user: User, lock: bool = False
) -> PaymentTransaction | None:
    query = (
        select(PaymentTransaction)
        .where(PaymentTransaction.id == payment_id)
        .options(
            selectinload(PaymentTransaction.station).selectinload(WashStation.car_wash),
            selectinload(PaymentTransaction.car_wash),
        )
    )
    if user.role not in {UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN}:
        if user.role in {UserRole.OWNER, UserRole.MANAGER, UserRole.SUPPORT}:
            query = query.where(
                exists().where(
                    CompanyUser.company_id == PaymentTransaction.company_id,
                    CompanyUser.user_id == user.id,
                )
            )
        else:
            query = query.where(PaymentTransaction.user_id == user.id)
    if lock:
        query = query.with_for_update()
    return cast(PaymentTransaction | None, await db.scalar(query))
