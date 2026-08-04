from app.core.config import get_settings
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.fake import FakePaymentProvider


def get_payment_provider() -> PaymentProvider:
    settings = get_settings()
    if settings.payment_provider == "fake":
        return FakePaymentProvider()
    raise RuntimeError(f"Unsupported payment provider: {settings.payment_provider}")
