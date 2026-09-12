import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import perf_counter
from typing import cast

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
            started = perf_counter()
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
                latency_ms=round((perf_counter() - started) * 1000, 2),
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

    async def get_delivery_status(self, *, provider: str, message_id: str) -> SmsDeliveryStatus:
        for route in self._routes:
            if not route.enabled or route.provider.provider_name != provider:
                continue
            status_method = getattr(route.provider, "get_delivery_status", None)
            if not callable(status_method):
                return SmsDeliveryStatus.UNKNOWN
            get_status = cast(
                Callable[..., Awaitable[SmsDeliveryStatus]],
                status_method,
            )
            return await get_status(message_id=message_id)
        return SmsDeliveryStatus.UNKNOWN
