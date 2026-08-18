from app.core.config import Settings, get_settings
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.fake import FakePaymentProvider


def get_payment_provider() -> PaymentProvider:
    settings = get_settings()
    if settings.payment_provider == "fake":
        if settings.is_production:
            raise RuntimeError("FakePaymentProvider is forbidden in production")
        return FakePaymentProvider()
    raise RuntimeError(f"Unsupported payment provider: {settings.payment_provider}")


def payment_configuration_readiness(settings: Settings | None = None) -> tuple[bool, str]:
    config = settings or get_settings()
    if config.payment_provider == "fake":
        if config.is_production:
            return False, "Fake payment provider is forbidden"
        return True, "ready"
    return False, "Configured payment provider adapter is unavailable"


def ensure_payment_startup_ready(settings: Settings | None = None) -> None:
    config = settings or get_settings()
    ready, reason = payment_configuration_readiness(config)
    if config.is_production and not ready:
        raise RuntimeError(reason)
