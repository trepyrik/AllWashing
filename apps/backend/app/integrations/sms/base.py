from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class SmsErrorCategory(StrEnum):
    INVALID_DESTINATION = "INVALID_DESTINATION"
    AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
    RATE_LIMITED = "RATE_LIMITED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    TEMPORARY_NETWORK_ERROR = "TEMPORARY_NETWORK_ERROR"
    MESSAGE_REJECTED = "MESSAGE_REJECTED"
    UNKNOWN = "UNKNOWN"


class SmsDeliveryStatus(StrEnum):
    ACCEPTED = "ACCEPTED"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class SmsDeliveryResult:
    provider: str
    message_id: str | None
    accepted: bool
    status: SmsDeliveryStatus
    retryable: bool
    provider_error_code_sanitized: str | None = None
    error_category: SmsErrorCategory | None = None


class SmsProvider(Protocol):
    provider_name: str

    async def send_message(
        self, *, phone: str, message: str, request_id: str
    ) -> SmsDeliveryResult: ...


class SmsStatusProvider(Protocol):
    async def get_delivery_status(self, *, message_id: str) -> SmsDeliveryStatus: ...
