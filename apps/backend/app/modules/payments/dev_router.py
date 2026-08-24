from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.errors import NotFoundError
from app.integrations.payment_provider.factory import get_payment_provider
from app.integrations.payment_provider.fake import sign_fake_webhook
from app.modules.equipment.models import EquipmentCommand
from app.modules.payments.models import PaymentProviderOperation, PaymentTransaction
from app.modules.payments.webhook_service import process_webhook
from app.modules.users.models import User, UserRole

router = APIRouter(
    prefix="/dev/fake-payments",
    tags=["development-only fake payments"],
)


def _ensure_dev() -> None:
    if get_settings().is_production or not get_settings().allow_fake_payment_provider:
        raise NotFoundError("not_found", "Resource not found")


async def _simulate(
    db: AsyncSession,
    payment_id: UUID,
    event_type: Literal["authorization.succeeded", "authorization.failed"],
    *,
    amount_delta: int = 0,
    currency: str | None = None,
    event_id: str | None = None,
) -> dict[str, str | bool]:
    _ensure_dev()
    payment = await db.scalar(select(PaymentTransaction).where(PaymentTransaction.id == payment_id))
    if payment is None or payment.provider_payment_id is None:
        raise NotFoundError("payment_not_found", "Payment not found")
    payload = {
        "event_id": event_id or str(uuid4()),
        "provider_payment_id": payment.provider_payment_id,
        "event_type": event_type,
        "amount_minor": payment.card_amount_minor + amount_delta,
        "currency": currency or payment.currency,
    }
    raw, signature = sign_fake_webhook(payload)
    await db.rollback()
    return await process_webhook(
        db, provider=get_payment_provider(), raw_body=raw, signature=signature
    )


@router.get("/{payment_id}/authorize", include_in_schema=False)
@router.post("/{payment_id}/authorize")
async def authorize(
    payment_id: UUID, db: Annotated[AsyncSession, Depends(get_db)]
) -> dict[str, str | bool]:
    return await _simulate(db, payment_id, "authorization.succeeded")


@router.post("/{payment_id}/fail")
async def fail(
    payment_id: UUID, db: Annotated[AsyncSession, Depends(get_db)]
) -> dict[str, str | bool]:
    return await _simulate(db, payment_id, "authorization.failed")


@router.post("/{payment_id}/invalid-amount")
async def invalid_amount(
    payment_id: UUID, db: Annotated[AsyncSession, Depends(get_db)]
) -> dict[str, str | bool]:
    return await _simulate(db, payment_id, "authorization.succeeded", amount_delta=1)


@router.post("/{payment_id}/invalid-currency")
async def invalid_currency(
    payment_id: UUID, db: Annotated[AsyncSession, Depends(get_db)]
) -> dict[str, str | bool]:
    return await _simulate(db, payment_id, "authorization.succeeded", currency="USD")


@router.post("/{payment_id}/duplicate-webhook")
async def duplicate(
    payment_id: UUID, db: Annotated[AsyncSession, Depends(get_db)]
) -> dict[str, str | bool]:
    duplicate_id = f"duplicate-{payment_id}"
    first = await _simulate(db, payment_id, "authorization.succeeded", event_id=duplicate_id)
    second = await _simulate(db, payment_id, "authorization.succeeded", event_id=duplicate_id)
    return {"status": str(first["status"]), "duplicate": bool(second["duplicate"])}


@router.get("/{payment_id}/diagnostics")
async def diagnostics(
    payment_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
) -> dict[str, object]:
    """Safe local lifecycle visibility; this router is absent in production."""
    _ensure_dev()
    payment = await db.get(PaymentTransaction, payment_id)
    if payment is None or (
        payment.user_id != user.id
        and user.role not in {UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN}
    ):
        raise NotFoundError("payment_not_found", "Payment not found")
    operations = list(
        (
            await db.scalars(
                select(PaymentProviderOperation).where(
                    PaymentProviderOperation.payment_id == payment.id
                )
            )
        ).all()
    )
    commands = (
        list(
            (
                await db.scalars(
                    select(EquipmentCommand).where(
                        EquipmentCommand.wash_session_id == payment.wash_session_id
                    )
                )
            ).all()
        )
        if payment.wash_session_id is not None
        else []
    )
    return {
        "payment_id": str(payment.id),
        "purpose": payment.purpose.value,
        "status": payment.status.value,
        "provider": payment.provider,
        "provider_payment_id": payment.provider_payment_id,
        "provider_transaction_id": payment.provider_transaction_id,
        "created_at": payment.created_at.isoformat(),
        "updated_at": payment.updated_at.isoformat(),
        "equipment_commands": [
            {"type": command.command_type.value, "status": command.status.value}
            for command in commands
        ],
        "provider_operations": [
            {"type": operation.operation_type.value, "status": operation.status.value}
            for operation in operations
        ],
    }
