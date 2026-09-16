from app.core.config import Settings, get_settings
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.bepaid import BePaidPaymentProvider
from app.integrations.payment_provider.fake import FakePaymentProvider
from app.integrations.payment_provider.http import PaymentHttpClient
from app.modules.payment_accounts.credentials import BePaidCredentials, PaymentCredentialResolver
from app.modules.payment_accounts.errors import (
    PaymentAccountEnvironmentMismatch,
    PaymentCredentialUnavailable,
)
from app.modules.payment_accounts.models import PaymentProviderAccount
from app.modules.payment_accounts.resolver import runtime_account_mode


def get_payment_provider() -> PaymentProvider:
    settings = get_settings()
    if settings.payment_provider == "fake":
        if settings.is_production or (
            settings.is_staging and not settings.staging_non_payment_acceptance
        ):
            raise RuntimeError("FakePaymentProvider is forbidden outside development and test")
        return FakePaymentProvider()
    raise RuntimeError(f"Unsupported payment provider: {settings.payment_provider}")


async def get_payment_provider_for_account(
    account: PaymentProviderAccount,
    credential_resolver: PaymentCredentialResolver,
    *,
    settings: Settings | None = None,
    http_client: PaymentHttpClient | None = None,
) -> PaymentProvider:
    config = settings or get_settings()
    if account.provider != config.payment_provider or account.provider_mode != runtime_account_mode(
        config
    ):
        raise PaymentAccountEnvironmentMismatch()
    credentials = await credential_resolver.resolve(account.credential_reference)
    if account.provider == "fake":
        if config.is_production or (
            config.is_staging and not config.staging_non_payment_acceptance
        ):
            raise PaymentAccountEnvironmentMismatch()
        return FakePaymentProvider()
    if account.provider == "bepaid":
        if (
            not isinstance(credentials, BePaidCredentials)
            or account.external_merchant_id != credentials.shop_id
        ):
            raise PaymentCredentialUnavailable()
        return BePaidPaymentProvider(
            account=account,
            credentials=credentials,
            settings=config,
            http_client=http_client,
        )
    raise RuntimeError("Configured payment provider adapter is unavailable")


def payment_configuration_readiness(settings: Settings | None = None) -> tuple[bool, str]:
    config = settings or get_settings()
    if config.payment_provider == "fake":
        if config.is_production or (
            config.is_staging and not config.staging_non_payment_acceptance
        ):
            return False, "Fake payment provider is forbidden"
        return True, "ready"
    if config.payment_provider == "bepaid":
        if config.is_production or config.payment_provider_mode.value != "sandbox":
            return False, "Configured payment provider adapter is unavailable"
        if (
            not config.bepaid_sandbox_shop_id
            or config.bepaid_sandbox_secret_key is None
            or not config.bepaid_sandbox_public_key
        ):
            return False, "Configured payment provider credentials are unavailable"
        return True, "ready"
    return False, "Configured payment provider adapter is unavailable"


def ensure_payment_startup_ready(settings: Settings | None = None) -> None:
    config = settings or get_settings()
    ready, reason = payment_configuration_readiness(config)
    if config.is_deployment_environment and not ready:
        raise RuntimeError(reason)
