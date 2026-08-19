from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx
import structlog

from app.core.config import Settings, get_settings
from app.integrations.payment_provider.errors import (
    ProviderAuthenticationError,
    ProviderConnectionError,
    ProviderNotFoundError,
    ProviderProtocolError,
    ProviderRejectedError,
    ProviderTemporaryError,
    ProviderTimeoutError,
    ProviderValidationError,
)

logger = structlog.get_logger()

SAFE_RETRY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})
MAX_PROVIDER_RESPONSE_BYTES = 1_000_000


@dataclass(frozen=True)
class ProviderHttpResponse:
    status_code: int
    payload: dict[str, Any]
    provider_request_id: str | None


class PaymentHttpClient:
    """Hardened HTTP foundation for future server-to-server provider adapters."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        config = settings or get_settings()
        self._max_retries = config.payment_max_retries
        timeout = httpx.Timeout(
            connect=config.payment_connect_timeout_seconds,
            read=config.payment_http_timeout_seconds,
            write=config.payment_http_timeout_seconds,
            pool=config.payment_connect_timeout_seconds,
        )
        self._client = httpx.AsyncClient(timeout=timeout, verify=True, transport=transport)

    async def __aenter__(self) -> "PaymentHttpClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def request(
        self,
        method: str,
        url: str,
        *,
        request_id: str,
        headers: Mapping[str, str] | None = None,
        json_body: Mapping[str, object] | None = None,
        idempotency_key: str | None = None,
        idempotency_header: str = "Idempotency-Key",
    ) -> ProviderHttpResponse:
        normalized_method = method.upper()
        retry_allowed = normalized_method in SAFE_RETRY_METHODS or idempotency_key is not None
        attempt_limit = 1 + (self._max_retries if retry_allowed else 0)
        request_headers = dict(headers or {})
        request_headers["X-Request-ID"] = request_id
        if idempotency_key is not None:
            request_headers[idempotency_header] = idempotency_key

        for attempt in range(1, attempt_limit + 1):
            try:
                response = await self._client.request(
                    normalized_method,
                    url,
                    headers=request_headers,
                    json=json_body,
                )
            except httpx.TimeoutException as exc:
                if attempt < attempt_limit:
                    self._log_retry(normalized_method, request_id, attempt, "timeout")
                    continue
                raise ProviderTimeoutError() from exc
            except httpx.ConnectError as exc:
                if attempt < attempt_limit:
                    self._log_retry(normalized_method, request_id, attempt, "connection")
                    continue
                raise ProviderConnectionError() from exc
            except httpx.HTTPError as exc:
                raise ProviderProtocolError() from exc

            provider_request_id = self._provider_request_id(response)
            if response.status_code in RETRYABLE_STATUS_CODES and attempt < attempt_limit:
                self._log_retry(normalized_method, request_id, attempt, "temporary_status")
                continue
            if not response.is_success:
                self._raise_for_status(response.status_code, provider_request_id)

            if response.status_code == 204 or not response.content:
                payload: dict[str, Any] = {}
            else:
                if len(response.content) > MAX_PROVIDER_RESPONSE_BYTES:
                    raise ProviderProtocolError(provider_request_id=provider_request_id)
                content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                if content_type != "application/json" and not content_type.endswith("+json"):
                    raise ProviderProtocolError(provider_request_id=provider_request_id)
                try:
                    decoded = response.json()
                except ValueError as exc:
                    raise ProviderProtocolError(provider_request_id=provider_request_id) from exc
                if not isinstance(decoded, dict):
                    raise ProviderProtocolError(provider_request_id=provider_request_id)
                payload = decoded
            return ProviderHttpResponse(
                status_code=response.status_code,
                payload=payload,
                provider_request_id=provider_request_id,
            )
        raise AssertionError("payment HTTP retry loop exhausted unexpectedly")

    @staticmethod
    def _provider_request_id(response: httpx.Response) -> str | None:
        value = response.headers.get("X-Request-ID") or response.headers.get("X-Correlation-ID")
        return str(value) if value else None

    @staticmethod
    def _raise_for_status(status_code: int, provider_request_id: str | None) -> None:
        if status_code == 404:
            raise ProviderNotFoundError(provider_request_id=provider_request_id)
        if status_code in {401, 403}:
            raise ProviderAuthenticationError(provider_request_id=provider_request_id)
        if status_code in {400, 422}:
            raise ProviderValidationError(provider_request_id=provider_request_id)
        if status_code in {402, 409}:
            raise ProviderRejectedError(provider_request_id=provider_request_id)
        if status_code in RETRYABLE_STATUS_CODES:
            raise ProviderTemporaryError(provider_request_id=provider_request_id)
        raise ProviderProtocolError(provider_request_id=provider_request_id)

    @staticmethod
    def _log_retry(method: str, request_id: str, attempt: int, reason: str) -> None:
        logger.warning(
            "payment_provider_request_retry",
            method=method,
            request_id=request_id,
            attempt=attempt,
            reason=reason,
        )
