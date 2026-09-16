from app.core.config import Settings, get_settings
from app.integrations.email.base import EmailProvider
from app.integrations.email.fake import FakeEmailProvider
from app.integrations.email.smtp import SmtpEmailProvider


def get_email_provider(settings: Settings | None = None) -> EmailProvider:
    config = settings or get_settings()
    if config.email_provider == "fake":
        if config.is_production or (config.is_staging and not config.staging_allow_fake_email):
            raise RuntimeError("Fake email delivery is forbidden outside development and test")
        return FakeEmailProvider()
    if config.email_provider == "smtp":
        return SmtpEmailProvider(config)
    raise RuntimeError("Configured email provider adapter is unavailable")
