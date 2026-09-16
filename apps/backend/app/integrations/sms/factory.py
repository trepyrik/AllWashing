from app.core.config import AppEnvironment, Settings, get_settings
from app.integrations.sms.base import SmsProvider
from app.integrations.sms.fake import FakeSmsProvider
from app.integrations.sms.router import SmsProviderRoute, SmsRouter
from app.integrations.sms.smsby import SmsByProvider


def _build_provider(name: str, config: Settings) -> SmsProvider:
    if name == "fake":
        if config.env == AppEnvironment.PRODUCTION or (
            config.env == AppEnvironment.STAGING and not config.staging_allow_fake_sms
        ):
            raise RuntimeError("Fake SMS delivery is forbidden in staging and production")
        return FakeSmsProvider()
    if name == "smsby":
        if config.smsby_api_key is None or not config.smsby_api_key.get_secret_value():
            raise RuntimeError("SMS.BY requires BACKEND_SMSBY_API_KEY")
        if not config.smsby_alphaname_id:
            raise RuntimeError("SMS.BY requires BACKEND_SMSBY_ALPHANAME_ID")
        if config.smsby_api_url.scheme != "https" or config.smsby_status_api_url.scheme != "https":
            raise RuntimeError("SMS.BY endpoints must use HTTPS")
        return SmsByProvider(
            api_url=str(config.smsby_api_url),
            status_api_url=str(config.smsby_status_api_url),
            api_key=config.smsby_api_key.get_secret_value(),
            alphaname_id=config.smsby_alphaname_id,
            timeout_seconds=config.sms_http_timeout_seconds,
            connect_timeout_seconds=config.sms_connect_timeout_seconds,
        )
    if name in {"a1", "mts", "life"}:
        raise RuntimeError(
            f"{name} direct SMS requires an approved business contract and documented API contract"
        )
    raise RuntimeError(f"Unknown SMS provider: {name}")


def get_sms_delivery_service(settings: Settings | None = None) -> SmsRouter:
    config = settings or get_settings()
    if config.sms_provider == "fake":
        names = ["fake"]
    elif config.sms_provider == "smsby":
        names = ["smsby"]
    elif config.sms_provider == "router":
        names = [
            name
            for name in (
                config.sms_primary_provider,
                config.sms_secondary_provider,
                config.sms_tertiary_provider,
            )
            if name is not None
        ]
    else:
        raise RuntimeError(f"Unknown SMS delivery mode: {config.sms_provider}")
    disabled = config.disabled_sms_provider_names
    routes = [
        SmsProviderRoute(provider=_build_provider(name, config), enabled=name not in disabled)
        for name in names
        if name not in disabled
    ]
    if not routes:
        raise RuntimeError("No enabled SMS provider is configured")
    return SmsRouter(routes)


def get_sms_provider(settings: Settings | None = None) -> SmsRouter:
    """Backward-compatible alias for callers outside the auth module."""
    return get_sms_delivery_service(settings)


def sms_configuration_readiness(settings: Settings | None = None) -> tuple[bool, str]:
    config = settings or get_settings()
    try:
        get_sms_delivery_service(config)
    except RuntimeError as exc:
        return False, str(exc)
    return True, "ready"


def ensure_sms_startup_ready(settings: Settings | None = None) -> None:
    ready, reason = sms_configuration_readiness(settings)
    if not ready:
        raise RuntimeError(reason)
