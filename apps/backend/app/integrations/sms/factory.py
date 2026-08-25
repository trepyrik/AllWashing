from app.core.config import Settings, get_settings
from app.integrations.sms.base import SmsProvider
from app.integrations.sms.fake import FakeSmsProvider


def get_sms_provider(settings: Settings | None = None) -> SmsProvider:
    config = settings or get_settings()
    if config.sms_provider == "fake":
        if config.is_production:
            raise RuntimeError("Fake SMS delivery is forbidden in production")
        return FakeSmsProvider()
    raise RuntimeError("Configured SMS provider adapter is unavailable")
