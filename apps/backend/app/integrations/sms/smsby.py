from collections.abc import Mapping
from typing import Any

import httpx

from app.integrations.sms.base import (
    SmsDeliveryResult,
    SmsDeliveryStatus,
    SmsErrorCategory,
)


class SmsByProvider:
    """SMS.BY adapter based on its documented v2.5 sendQuickSMS contract."""

    provider_name = "smsby"

    def __init__(
        self,
        *,
        api_url: str,
        status_api_url: str,
        api_key: str,
        alphaname_id: str,
        timeout_seconds: float,
        connect_timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_url = api_url
        self._status_api_url = status_api_url
        self._api_key = api_key
        self._alphaname_id = alphaname_id
        self._timeout = httpx.Timeout(timeout_seconds, connect=connect_timeout_seconds)
        self._transport = transport

    async def send_message(self, *, phone: str, message: str, request_id: str) -> SmsDeliveryResult:
        del request_id  # SMS.BY quick-send does not document an idempotency-key parameter.
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                verify=True,
                transport=self._transport,
            ) as client:
                response = await client.post(
                    self._api_url,
                    params={
                        "token": self._api_key,
                        "message": message,
                        "phone": phone.removeprefix("+"),
                        "alphaname_id": self._alphaname_id,
                    },
                    headers={"Accept": "application/json"},
                )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            return self._failure(
                SmsErrorCategory.TEMPORARY_NETWORK_ERROR,
                code="CONNECTION_FAILED",
                retryable=True,
            )
        except httpx.ReadTimeout:
            return self._failure(
                SmsErrorCategory.TEMPORARY_NETWORK_ERROR,
                code="RESPONSE_TIMEOUT_AMBIGUOUS",
                retryable=False,
            )
        except httpx.RequestError:
            return self._failure(
                SmsErrorCategory.UNKNOWN,
                code="REQUEST_OUTCOME_AMBIGUOUS",
                retryable=False,
            )

        if response.status_code == 429:
            return self._failure(SmsErrorCategory.RATE_LIMITED, code="HTTP_429", retryable=True)
        if response.status_code >= 500:
            return self._failure(
                SmsErrorCategory.PROVIDER_UNAVAILABLE,
                code=f"HTTP_{response.status_code}",
                retryable=True,
            )
        if response.status_code in {401, 403}:
            return self._failure(
                SmsErrorCategory.AUTHENTICATION_FAILED,
                code=f"HTTP_{response.status_code}",
                retryable=False,
            )
        if response.status_code in {400, 404, 422}:
            return self._failure(
                SmsErrorCategory.MESSAGE_REJECTED,
                code=f"HTTP_{response.status_code}",
                retryable=False,
            )
        if response.status_code != 200:
            return self._failure(
                SmsErrorCategory.UNKNOWN,
                code=f"HTTP_{response.status_code}",
                retryable=False,
            )

        try:
            payload: Mapping[str, Any] = response.json()
            message_id_value = payload["sms_id"]
            if isinstance(message_id_value, bool) or not str(message_id_value).isdigit():
                raise ValueError("invalid sms id")
            message_id = str(message_id_value)
        except (TypeError, ValueError, KeyError):
            return self._failure(
                SmsErrorCategory.UNKNOWN,
                code="MALFORMED_SUCCESS_RESPONSE",
                retryable=False,
            )
        return SmsDeliveryResult(
            provider=self.provider_name,
            message_id=message_id,
            accepted=True,
            status=SmsDeliveryStatus.ACCEPTED,
            retryable=False,
        )

    async def get_delivery_status(self, *, message_id: str) -> SmsDeliveryStatus:
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                verify=True,
                transport=self._transport,
            ) as client:
                response = await client.get(
                    self._status_api_url,
                    params={"token": self._api_key, "sms_id": message_id},
                    headers={"Accept": "application/json"},
                )
        except httpx.RequestError:
            return SmsDeliveryStatus.UNKNOWN
        if response.status_code != 200:
            return SmsDeliveryStatus.UNKNOWN
        try:
            payload: Mapping[str, Any] = response.json()
        except (TypeError, ValueError):
            return SmsDeliveryStatus.UNKNOWN
        if not isinstance(payload, Mapping):
            return SmsDeliveryStatus.UNKNOWN
        if payload.get("delivered"):
            return SmsDeliveryStatus.DELIVERED
        if payload.get("sent"):
            return SmsDeliveryStatus.ACCEPTED
        status = str(payload.get("status", "")).upper()
        if status in {"DELIVERED", "DELIVERY_OK"}:
            return SmsDeliveryStatus.DELIVERED
        if status in {"FAILED", "ERROR", "REJECTED"}:
            return SmsDeliveryStatus.FAILED
        if status in {"EXPIRED", "EXPIRE"}:
            return SmsDeliveryStatus.EXPIRED
        if status in {"NEW", "SENT", "ACCEPTED", "PROCESSING"}:
            return SmsDeliveryStatus.ACCEPTED
        return SmsDeliveryStatus.UNKNOWN

    def _failure(
        self, category: SmsErrorCategory, *, code: str, retryable: bool
    ) -> SmsDeliveryResult:
        return SmsDeliveryResult(
            provider=self.provider_name,
            message_id=None,
            accepted=False,
            status=SmsDeliveryStatus.FAILED,
            retryable=retryable,
            provider_error_code_sanitized=code,
            error_category=category,
        )
