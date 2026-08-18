import httpx
import pytest

from app.core.config import Settings
from app.integrations.payment_provider.errors import (
    ProviderConnectionError,
    ProviderTimeoutError,
)
from app.integrations.payment_provider.http import PaymentHttpClient


def client_settings(*, max_retries: int = 0) -> Settings:
    return Settings(
        secret_key="test-secret-key-that-is-at-least-32-characters",
        payment_max_retries=max_retries,
    )


@pytest.mark.asyncio
async def test_provider_timeout_is_mapped() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("provider timed out", request=request)

    async with PaymentHttpClient(
        settings=client_settings(), transport=httpx.MockTransport(timeout)
    ) as client:
        with pytest.raises(ProviderTimeoutError):
            await client.request("GET", "https://provider.test/status", request_id="req-1")


@pytest.mark.asyncio
async def test_provider_connection_failure_is_mapped() -> None:
    def connection_failure(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("provider unavailable", request=request)

    async with PaymentHttpClient(
        settings=client_settings(), transport=httpx.MockTransport(connection_failure)
    ) as client:
        with pytest.raises(ProviderConnectionError):
            await client.request("GET", "https://provider.test/status", request_id="req-2")


@pytest.mark.asyncio
async def test_unsafe_request_is_not_retried_without_idempotency() -> None:
    attempts = 0

    def connection_failure(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectError("provider unavailable", request=request)

    async with PaymentHttpClient(
        settings=client_settings(max_retries=3),
        transport=httpx.MockTransport(connection_failure),
    ) as client:
        with pytest.raises(ProviderConnectionError):
            await client.request(
                "POST",
                "https://provider.test/authorizations",
                request_id="req-3",
                json_body={"amount_minor": 1000},
            )

    assert attempts == 1


@pytest.mark.asyncio
async def test_idempotent_unsafe_request_uses_controlled_retry_limit() -> None:
    attempts = 0

    def connection_failure(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectError("provider unavailable", request=request)

    async with PaymentHttpClient(
        settings=client_settings(max_retries=2),
        transport=httpx.MockTransport(connection_failure),
    ) as client:
        with pytest.raises(ProviderConnectionError):
            await client.request(
                "POST",
                "https://provider.test/authorizations",
                request_id="req-4",
                idempotency_key="payment-123",
            )

    assert attempts == 3
