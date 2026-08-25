import hashlib
from dataclasses import dataclass

import structlog

from app.integrations.sms.base import (
    SmsDeliveryResult,
    SmsDeliveryStatus,
    SmsErrorCategory,
    SmsProvider,
)

logger = structlog.get_logger()


@dataclass(frozen=True, slots=True)
class SmsProviderRoute:
    provider: SmsProvider
    enabled: bool = True


class SmsRouter:
    """Sequential, bounded SMS provider routing independent of subscriber carrier."""

    def __init__(self, routes: list[SmsProviderRoute]) -> None:
        self._routes = routes

    async def send_otp(self, *, phone: str, message: str, request_id: str) -> SmsDeliveryResult:
        attempted: set[str] = set()
        last_failure: SmsDeliveryResult | None = None
        phone_hash = hashlib.sha256(phone.encode()).hexdigest()[:12]

        for route in self._routes:
            provider = route.provider
            if not route.enabled or provider.provider_name in attempted:
                continue
            attempted.add(provider.provider_name)
            result = await provider.send_message(
                phone=phone,
                message=message,
                request_id=request_id,
            )
            logger.info(
                "sms_delivery_attempt",
                sms_request_id=request_id,
                provider=result.provider,
                phone_hash=phone_hash,
                provider_message_id=result.message_id,
                accepted=result.accepted,
                status=result.status,
                error_category=result.error_category,
                retryable=result.retryable,
            )
            if result.accepted:
                return result
            last_failure = result
            if not result.retryable:
                return result

        if last_failure is not None:
            return last_failure
        return SmsDeliveryResult(
            provider="router",
            message_id=None,
            accepted=False,
            status=SmsDeliveryStatus.FAILED,
            retryable=False,
            provider_error_code_sanitized="NO_ENABLED_PROVIDER",
            error_category=SmsErrorCategory.PROVIDER_UNAVAILABLE,
        )
