from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import PaymentProviderMode, Settings, get_settings
from app.core.errors import NotFoundError
from app.modules.car_washes.models import WashStation
from app.modules.payment_accounts.errors import (
    PaymentAccountDisabled,
    PaymentAccountEnvironmentMismatch,
    PaymentAccountNotConfigured,
    PaymentAccountRoutingConflict,
    PaymentAccountSuspended,
)
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)


def runtime_account_mode(settings: Settings) -> PaymentProviderAccountMode:
    if settings.payment_provider_mode == PaymentProviderMode.PRODUCTION:
        return PaymentProviderAccountMode.PRODUCTION
    return PaymentProviderAccountMode.SANDBOX


class PaymentAccountResolver:
    def __init__(self, db: AsyncSession, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()

    async def resolve_for_station(
        self,
        station_id: UUID,
        *,
        expected_company_id: UUID | None = None,
        lock: bool = False,
    ) -> PaymentProviderAccount:
        station = await self.db.scalar(
            select(WashStation)
            .where(WashStation.id == station_id)
            .options(selectinload(WashStation.car_wash))
        )
        if station is None:
            raise NotFoundError("station_not_found", "Station not found")
        company_id = station.car_wash.company_id
        if company_id is None or (
            expected_company_id is not None and company_id != expected_company_id
        ):
            raise PaymentAccountNotConfigured()

        query = select(PaymentProviderAccount).where(
            PaymentProviderAccount.company_id == company_id,
            PaymentProviderAccount.provider == self.settings.payment_provider,
            or_(
                PaymentProviderAccount.car_wash_id == station.car_wash_id,
                PaymentProviderAccount.car_wash_id.is_(None),
            ),
        )
        if lock:
            query = query.with_for_update()
        accounts = list((await self.db.scalars(query)).all())
        return self.select_account(
            accounts,
            car_wash_id=station.car_wash_id,
            expected_mode=runtime_account_mode(self.settings),
        )

    @staticmethod
    def select_account(
        accounts: Sequence[PaymentProviderAccount],
        *,
        car_wash_id: UUID,
        expected_mode: PaymentProviderAccountMode,
    ) -> PaymentProviderAccount:
        wash_active = [
            account
            for account in accounts
            if account.car_wash_id == car_wash_id
            and account.status == PaymentProviderAccountStatus.ACTIVE
        ]
        wash_matching = [
            account for account in wash_active if account.provider_mode == expected_mode
        ]
        if len(wash_matching) > 1:
            raise PaymentAccountRoutingConflict()
        if wash_matching:
            (account,) = wash_matching
            return account
        if wash_active:
            raise PaymentAccountEnvironmentMismatch()

        company_active_defaults = [
            account
            for account in accounts
            if account.car_wash_id is None
            and account.is_default
            and account.status == PaymentProviderAccountStatus.ACTIVE
        ]
        company_matching = [
            account for account in company_active_defaults if account.provider_mode == expected_mode
        ]
        if len(company_matching) > 1:
            raise PaymentAccountRoutingConflict()
        if company_matching:
            (account,) = company_matching
            return account
        if company_active_defaults:
            raise PaymentAccountEnvironmentMismatch()

        applicable = [
            account
            for account in accounts
            if account.car_wash_id == car_wash_id
            or (account.car_wash_id is None and account.is_default)
        ]
        if any(account.status == PaymentProviderAccountStatus.SUSPENDED for account in applicable):
            raise PaymentAccountSuspended()
        if any(account.status == PaymentProviderAccountStatus.DISABLED for account in applicable):
            raise PaymentAccountDisabled()
        raise PaymentAccountNotConfigured()


def validate_webhook_merchant_identity(
    account: PaymentProviderAccount, provider_merchant_id: str
) -> bool:
    return account.external_merchant_id == provider_merchant_id
