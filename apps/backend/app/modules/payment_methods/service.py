from typing import cast
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.modules.payment_methods.models import SavedPaymentMethod, SavedPaymentMethodStatus
from app.modules.users.models import User

SAVED_CARD_UNAVAILABLE = "SAVED_CARD_UNAVAILABLE"


def card_on_file_available(settings: Settings | None = None) -> bool:
    # The current bePaid adapter and repository documentation contain no verified
    # tokenization/card-on-file contract. Configuration alone must never invent one.
    del settings
    return False


async def list_payment_methods(db: AsyncSession, *, user: User) -> list[SavedPaymentMethod]:
    rows = await db.scalars(
        select(SavedPaymentMethod)
        .where(
            SavedPaymentMethod.user_id == user.id,
            SavedPaymentMethod.status == SavedPaymentMethodStatus.ACTIVE,
        )
        .order_by(SavedPaymentMethod.is_default.desc(), SavedPaymentMethod.created_at)
    )
    return list(rows)


async def get_owned_active_method(
    db: AsyncSession, *, user: User, payment_method_id: UUID, lock: bool = False
) -> SavedPaymentMethod:
    query = select(SavedPaymentMethod).where(
        SavedPaymentMethod.id == payment_method_id,
        SavedPaymentMethod.user_id == user.id,
        SavedPaymentMethod.status == SavedPaymentMethodStatus.ACTIVE,
    )
    if lock:
        query = query.with_for_update()
    method = cast(SavedPaymentMethod | None, await db.scalar(query))
    if method is None:
        raise HTTPException(status_code=404, detail="Payment method not found")
    return method


async def set_default_method(
    db: AsyncSession, *, user: User, payment_method_id: UUID
) -> SavedPaymentMethod:
    await db.execute(
        select(SavedPaymentMethod).where(SavedPaymentMethod.user_id == user.id).with_for_update()
    )
    method = await get_owned_active_method(
        db, user=user, payment_method_id=payment_method_id, lock=True
    )
    active = await db.scalars(
        select(SavedPaymentMethod).where(
            SavedPaymentMethod.user_id == user.id,
            SavedPaymentMethod.status == SavedPaymentMethodStatus.ACTIVE,
        )
    )
    for candidate in active:
        candidate.is_default = False
    await db.flush()
    method.is_default = True
    await db.commit()
    await db.refresh(method)
    return method


async def unlink_method(db: AsyncSession, *, user: User, payment_method_id: UUID) -> None:
    method = await get_owned_active_method(
        db, user=user, payment_method_id=payment_method_id, lock=True
    )
    method.status = SavedPaymentMethodStatus.REVOKED
    method.is_default = False
    await db.commit()


def capability(settings: Settings | None = None) -> dict[str, object]:
    config = settings or get_settings()
    return {
        "status": "AVAILABLE" if card_on_file_available(config) else SAVED_CARD_UNAVAILABLE,
        "provider": config.payment_provider,
        "hosted_checkout_fallback": True,
    }
