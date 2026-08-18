from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.correlation import current_or_create_request_id
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.modules.audit.service import add_audit
from app.modules.car_washes.models import CarWash, Company, CompanyUser
from app.modules.payment_accounts.errors import PaymentAccountRoutingConflict
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountStatus,
)
from app.modules.payment_accounts.resolver import runtime_account_mode
from app.modules.payment_accounts.schemas import (
    OwnerPaymentAccountStatus,
    PaymentProviderAccountCreate,
    PaymentProviderAccountPatch,
)
from app.modules.users.models import User, UserRole


def _audit_data(account: PaymentProviderAccount) -> dict[str, str | None]:
    return {
        "account_id": str(account.id),
        "company_id": str(account.company_id),
        "car_wash_id": str(account.car_wash_id) if account.car_wash_id else None,
        "provider": account.provider,
        "provider_mode": account.provider_mode.value,
        "status": account.status.value,
        "request_id": current_or_create_request_id(),
    }


def _audit(
    db: AsyncSession,
    account: PaymentProviderAccount,
    *,
    event_type: str,
    actor_user_id: UUID,
) -> None:
    add_audit(
        db,
        event_type=event_type,
        entity_type="payment_provider_account",
        entity_id=account.id,
        actor_user_id=actor_user_id,
        data=_audit_data(account),
    )


async def _lock_account(db: AsyncSession, account_id: UUID) -> PaymentProviderAccount:
    account = await db.scalar(
        select(PaymentProviderAccount)
        .where(PaymentProviderAccount.id == account_id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if account is None:
        raise NotFoundError("payment_account_not_found", "Payment account not found")
    return account


async def _lock_company(db: AsyncSession, company_id: UUID) -> None:
    if (
        await db.scalar(select(Company.id).where(Company.id == company_id).with_for_update())
        is None
    ):
        raise NotFoundError("company_not_found", "Company not found")


async def _lock_company_then_account(db: AsyncSession, account_id: UUID) -> PaymentProviderAccount:
    candidate = await get_account(db, account_id)
    await _lock_company(db, candidate.company_id)
    return await _lock_account(db, account_id)


async def create_account(
    db: AsyncSession,
    *,
    payload: PaymentProviderAccountCreate,
    actor_user_id: UUID,
) -> PaymentProviderAccount:
    company = await db.get(Company, payload.company_id)
    if company is None:
        raise NotFoundError("company_not_found", "Company not found")
    if payload.car_wash_id is not None:
        wash = await db.get(CarWash, payload.car_wash_id)
        if wash is None:
            raise NotFoundError("car_wash_not_found", "Car wash not found")
        if wash.company_id != payload.company_id:
            raise ForbiddenError(
                "payment_account_cross_tenant_scope",
                "Car wash is unavailable for this company",
            )
    account = PaymentProviderAccount(
        **payload.model_dump(),
        status=PaymentProviderAccountStatus.PENDING,
        is_default=False,
    )
    db.add(account)
    await db.flush()
    _audit(db, account, event_type="PAYMENT_ACCOUNT_CREATED", actor_user_id=actor_user_id)
    return account


async def list_accounts(
    db: AsyncSession,
    *,
    company_id: UUID | None = None,
    car_wash_id: UUID | None = None,
) -> list[PaymentProviderAccount]:
    query = select(PaymentProviderAccount).order_by(PaymentProviderAccount.created_at)
    if company_id is not None:
        query = query.where(PaymentProviderAccount.company_id == company_id)
    if car_wash_id is not None:
        query = query.where(PaymentProviderAccount.car_wash_id == car_wash_id)
    return list((await db.scalars(query)).all())


async def get_account(db: AsyncSession, account_id: UUID) -> PaymentProviderAccount:
    account = await db.get(PaymentProviderAccount, account_id)
    if account is None:
        raise NotFoundError("payment_account_not_found", "Payment account not found")
    return account


async def update_account(
    db: AsyncSession,
    *,
    account_id: UUID,
    payload: PaymentProviderAccountPatch,
    actor_user_id: UUID,
) -> PaymentProviderAccount:
    account = await _lock_account(db, account_id)
    if account.status == PaymentProviderAccountStatus.DISABLED:
        raise ConflictError("payment_account_disabled", "Disabled account cannot be updated")
    assert payload.credential_reference is not None
    account.credential_reference = payload.credential_reference
    account.updated_at = datetime.now(UTC)
    _audit(db, account, event_type="PAYMENT_ACCOUNT_UPDATED", actor_user_id=actor_user_id)
    await db.flush()
    return account


async def activate_account(
    db: AsyncSession, *, account_id: UUID, actor_user_id: UUID
) -> PaymentProviderAccount:
    account = await _lock_company_then_account(db, account_id)
    if account.status == PaymentProviderAccountStatus.DISABLED:
        raise ConflictError("payment_account_disabled", "Disabled account cannot be activated")
    if account.car_wash_id is not None:
        conflicting = await db.scalar(
            select(PaymentProviderAccount.id).where(
                PaymentProviderAccount.id != account.id,
                PaymentProviderAccount.car_wash_id == account.car_wash_id,
                PaymentProviderAccount.provider == account.provider,
                PaymentProviderAccount.provider_mode == account.provider_mode,
                PaymentProviderAccount.status == PaymentProviderAccountStatus.ACTIVE,
            )
        )
        if conflicting is not None:
            raise PaymentAccountRoutingConflict()
    elif account.is_default:
        conflicting = await db.scalar(
            select(PaymentProviderAccount.id).where(
                PaymentProviderAccount.id != account.id,
                PaymentProviderAccount.company_id == account.company_id,
                PaymentProviderAccount.car_wash_id.is_(None),
                PaymentProviderAccount.provider == account.provider,
                PaymentProviderAccount.provider_mode == account.provider_mode,
                PaymentProviderAccount.status == PaymentProviderAccountStatus.ACTIVE,
                PaymentProviderAccount.is_default.is_(True),
            )
        )
        if conflicting is not None:
            raise PaymentAccountRoutingConflict()
    now = datetime.now(UTC)
    account.status = PaymentProviderAccountStatus.ACTIVE
    account.activated_at = now
    account.suspended_at = None
    account.updated_at = now
    _audit(db, account, event_type="PAYMENT_ACCOUNT_ACTIVATED", actor_user_id=actor_user_id)
    await db.flush()
    return account


async def suspend_account(
    db: AsyncSession, *, account_id: UUID, actor_user_id: UUID
) -> PaymentProviderAccount:
    account = await _lock_company_then_account(db, account_id)
    if account.status != PaymentProviderAccountStatus.ACTIVE:
        raise ConflictError("payment_account_not_active", "Payment account is not active")
    now = datetime.now(UTC)
    account.status = PaymentProviderAccountStatus.SUSPENDED
    account.is_default = False
    account.suspended_at = now
    account.updated_at = now
    _audit(db, account, event_type="PAYMENT_ACCOUNT_SUSPENDED", actor_user_id=actor_user_id)
    await db.flush()
    return account


async def disable_account(
    db: AsyncSession, *, account_id: UUID, actor_user_id: UUID
) -> PaymentProviderAccount:
    account = await _lock_company_then_account(db, account_id)
    if account.status == PaymentProviderAccountStatus.DISABLED:
        raise ConflictError("payment_account_disabled", "Payment account is already disabled")
    now = datetime.now(UTC)
    account.status = PaymentProviderAccountStatus.DISABLED
    account.is_default = False
    account.disabled_at = now
    account.updated_at = now
    _audit(db, account, event_type="PAYMENT_ACCOUNT_DISABLED", actor_user_id=actor_user_id)
    await db.flush()
    return account


async def make_default_account(
    db: AsyncSession, *, account_id: UUID, actor_user_id: UUID
) -> PaymentProviderAccount:
    account = await _lock_company_then_account(db, account_id)
    if account.car_wash_id is not None:
        raise ConflictError(
            "payment_account_invalid_default_scope",
            "Only a company payment account can be the default",
        )
    if account.status != PaymentProviderAccountStatus.ACTIVE:
        raise ConflictError("payment_account_not_active", "Payment account is not active")
    peers = list(
        (
            await db.scalars(
                select(PaymentProviderAccount)
                .where(
                    PaymentProviderAccount.company_id == account.company_id,
                    PaymentProviderAccount.car_wash_id.is_(None),
                    PaymentProviderAccount.provider == account.provider,
                    PaymentProviderAccount.provider_mode == account.provider_mode,
                )
                .with_for_update()
            )
        ).all()
    )
    for peer in peers:
        peer.is_default = False
    await db.flush()
    account.is_default = True
    account.updated_at = datetime.now(UTC)
    _audit(
        db,
        account,
        event_type="PAYMENT_ACCOUNT_DEFAULT_CHANGED",
        actor_user_id=actor_user_id,
    )
    await db.flush()
    return account


async def owner_account_status(
    db: AsyncSession, *, car_wash_id: UUID, user: User
) -> OwnerPaymentAccountStatus:
    wash = await db.get(CarWash, car_wash_id)
    if wash is None or wash.company_id is None:
        raise NotFoundError("car_wash_not_found", "Car wash not found")
    if user.role not in {UserRole.PLATFORM_ADMIN, UserRole.SUPER_ADMIN}:
        membership = await db.scalar(
            select(CompanyUser.id).where(
                CompanyUser.company_id == wash.company_id,
                CompanyUser.user_id == user.id,
            )
        )
        if membership is None:
            raise ForbiddenError("car_wash_unavailable", "Car wash is unavailable")
    settings = get_settings()
    mode = runtime_account_mode(settings)
    accounts = list(
        (
            await db.scalars(
                select(PaymentProviderAccount).where(
                    PaymentProviderAccount.company_id == wash.company_id,
                    PaymentProviderAccount.provider == settings.payment_provider,
                    PaymentProviderAccount.provider_mode == mode,
                    or_(
                        PaymentProviderAccount.car_wash_id == wash.id,
                        PaymentProviderAccount.car_wash_id.is_(None),
                    ),
                )
            )
        ).all()
    )
    wash_accounts = [account for account in accounts if account.car_wash_id == wash.id]
    company_defaults = [
        account for account in accounts if account.car_wash_id is None and account.is_default
    ]
    candidates = wash_accounts if wash_accounts else company_defaults
    if len(candidates) != 1:
        return OwnerPaymentAccountStatus(configured=False)
    (account,) = candidates
    return OwnerPaymentAccountStatus(
        configured=True,
        provider=account.provider,
        mode=account.provider_mode,
        status=account.status,
        car_wash_specific=account.car_wash_id is not None,
    )
