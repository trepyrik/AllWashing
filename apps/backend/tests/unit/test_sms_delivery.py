from dataclasses import dataclass, field

import httpx
import pytest
from fastapi import HTTPException

from app.integrations.sms.base import (
    SmsDeliveryResult,
    SmsDeliveryStatus,
    SmsErrorCategory,
)
from app.integrations.sms.factory import sms_configuration_readiness
from app.integrations.sms.fake import FakeSmsProvider
from app.integrations.sms.router import SmsProviderRoute, SmsRouter
from app.integrations.sms.smsby import SmsByProvider
from app.modules.auth.service import normalize_phone


def result(
    provider: str,
    *,
    accepted: bool,
    retryable: bool = False,
    category: SmsErrorCategory | None = None,
) -> SmsDeliveryResult:
    return SmsDeliveryResult(
        provider=provider,
        message_id=f"{provider}-message" if accepted else None,
        accepted=accepted,
        status=SmsDeliveryStatus.ACCEPTED if accepted else SmsDeliveryStatus.FAILED,
        retryable=retryable,
        error_category=category,
        provider_error_code_sanitized=None if accepted else "SAFE_CODE",
    )


@dataclass
class StubProvider:
    provider_name: str
    responses: list[SmsDeliveryResult]
    calls: list[str] = field(default_factory=list)

    async def send_message(self, *, phone: str, message: str, request_id: str) -> SmsDeliveryResult:
        del phone, message
        self.calls.append(request_id)
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_primary_accepts_without_calling_secondary() -> None:
    primary = StubProvider("primary", [result("primary", accepted=True)])
    secondary = StubProvider("secondary", [result("secondary", accepted=True)])
    delivered = await SmsRouter([SmsProviderRoute(primary), SmsProviderRoute(secondary)]).send_otp(
        phone="+375291234567", message="safe", request_id="challenge-1"
    )
    assert delivered.provider == "primary"
    assert primary.calls == ["challenge-1"]
    assert secondary.calls == []


@pytest.mark.asyncio
async def test_retryable_failure_falls_back_in_configured_order() -> None:
    call_order: list[str] = []

    @dataclass
    class OrderedProvider(StubProvider):
        async def send_message(
            self, *, phone: str, message: str, request_id: str
        ) -> SmsDeliveryResult:
            call_order.append(self.provider_name)
            return await super().send_message(phone=phone, message=message, request_id=request_id)

    primary = OrderedProvider(
        "primary",
        [
            result(
                "primary",
                accepted=False,
                retryable=True,
                category=SmsErrorCategory.PROVIDER_UNAVAILABLE,
            )
        ],
    )
    secondary = OrderedProvider("secondary", [result("secondary", accepted=True)])
    delivered = await SmsRouter([SmsProviderRoute(primary), SmsProviderRoute(secondary)]).send_otp(
        phone="+375291234567", message="safe", request_id="challenge-2"
    )
    assert delivered.provider == "secondary"
    assert call_order == ["primary", "secondary"]


@pytest.mark.asyncio
async def test_definitive_invalid_destination_does_not_fallback() -> None:
    primary = StubProvider(
        "primary",
        [
            result(
                "primary",
                accepted=False,
                category=SmsErrorCategory.INVALID_DESTINATION,
            )
        ],
    )
    secondary = StubProvider("secondary", [result("secondary", accepted=True)])
    rejected = await SmsRouter([SmsProviderRoute(primary), SmsProviderRoute(secondary)]).send_otp(
        phone="+375291234567", message="safe", request_id="challenge-3"
    )
    assert rejected.error_category == SmsErrorCategory.INVALID_DESTINATION
    assert secondary.calls == []


@pytest.mark.asyncio
async def test_all_providers_unavailable_returns_sanitized_failure() -> None:
    providers = [
        StubProvider(
            name,
            [
                result(
                    name,
                    accepted=False,
                    retryable=True,
                    category=SmsErrorCategory.PROVIDER_UNAVAILABLE,
                )
            ],
        )
        for name in ("first", "second", "third")
    ]
    rejected = await SmsRouter([SmsProviderRoute(item) for item in providers]).send_otp(
        phone="+375291234567", message="safe", request_id="challenge-4"
    )
    assert rejected.accepted is False
    assert rejected.provider_error_code_sanitized == "SAFE_CODE"
    assert [item.calls for item in providers] == [["challenge-4"]] * 3


@pytest.mark.asyncio
async def test_duplicate_provider_and_disabled_route_are_skipped() -> None:
    disabled = StubProvider("disabled", [result("disabled", accepted=True)])
    first = StubProvider(
        "same",
        [
            result(
                "same",
                accepted=False,
                retryable=True,
                category=SmsErrorCategory.PROVIDER_UNAVAILABLE,
            )
        ],
    )
    duplicate = StubProvider("same", [result("same", accepted=True)])
    final = StubProvider("final", [result("final", accepted=True)])
    delivered = await SmsRouter(
        [
            SmsProviderRoute(disabled, enabled=False),
            SmsProviderRoute(first),
            SmsProviderRoute(duplicate),
            SmsProviderRoute(final),
        ]
    ).send_otp(phone="+375291234567", message="safe", request_id="challenge-5")
    assert delivered.provider == "final"
    assert disabled.calls == duplicate.calls == []
    assert first.calls == final.calls == ["challenge-5"]


@pytest.mark.asyncio
async def test_fake_provider_is_deterministic_and_does_not_return_message() -> None:
    provider = FakeSmsProvider()
    first = await provider.send_message(
        phone="+375291234567", message="secret code", request_id="challenge-fixed"
    )
    second = await provider.send_message(
        phone="+375331234567", message="different code", request_id="challenge-fixed"
    )
    assert first == second
    assert first.message_id == "fake:challenge-fixed"


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [
        ("+375 29 123-45-67", "+375291234567"),
        ("8 (033) 123-45-67", "+375331234567"),
        ("44 123 45 67", "+375441234567"),
        ("+375 25 503-61-69", "+375255036169"),
    ],
)
def test_belarus_mobile_formats_share_one_normalization_path(raw: str, normalized: str) -> None:
    assert normalize_phone(raw) == normalized


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "raw",
    [
        "+375 29 123-45-67",
        "8 (033) 123-45-67",
        "44 123 45 67",
        "+375 25 503-61-69",
    ],
)
async def test_belarus_mobile_numbers_use_the_same_delivery_service(raw: str) -> None:
    delivered = await SmsRouter([SmsProviderRoute(FakeSmsProvider())]).send_otp(
        phone=normalize_phone(raw),
        message="safe",
        request_id="same-interface",
    )
    assert delivered.accepted is True
    assert delivered.provider == "fake"


@pytest.mark.parametrize("raw", ["+12125550123", "+375171234567", "not-a-phone"])
def test_non_belarus_or_non_mobile_destinations_are_rejected(raw: str) -> None:
    with pytest.raises(HTTPException):
        normalize_phone(raw)


def smsby_provider(transport: httpx.AsyncBaseTransport) -> SmsByProvider:
    return SmsByProvider(
        api_url="https://app.sms.by/api/v1/sendQuickSMS",
        status_api_url="https://app.sms.by/api/v1/checkSMS",
        api_key="test-api-key",
        alphaname_id="123",
        timeout_seconds=5,
        connect_timeout_seconds=1,
        transport=transport,
    )


@pytest.mark.asyncio
async def test_smsby_normalizes_documented_acceptance_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["phone"] == "375291234567"
        assert request.url.params["alphaname_id"] == "123"
        assert request.url.params["token"] == "test-api-key"
        return httpx.Response(200, json={"sms_id": 2197871, "status": "NEW", "parts": 1})

    delivered = await smsby_provider(httpx.MockTransport(handler)).send_message(
        phone="+375291234567", message="OTP template", request_id="challenge-6"
    )
    assert delivered.accepted is True
    assert delivered.message_id == "2197871"
    assert delivered.status == SmsDeliveryStatus.ACCEPTED


@pytest.mark.asyncio
async def test_smsby_read_timeout_is_not_retried_to_avoid_duplicate_sms() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("ambiguous", request=request)

    rejected = await smsby_provider(httpx.MockTransport(handler)).send_message(
        phone="+375291234567", message="OTP template", request_id="challenge-7"
    )
    assert rejected.retryable is False
    assert rejected.provider_error_code_sanitized == "RESPONSE_TIMEOUT_AMBIGUOUS"


@pytest.mark.asyncio
async def test_smsby_http_errors_are_sanitized_and_classified() -> None:
    for status_code, category, retryable in (
        (400, SmsErrorCategory.MESSAGE_REJECTED, False),
        (429, SmsErrorCategory.RATE_LIMITED, True),
        (503, SmsErrorCategory.PROVIDER_UNAVAILABLE, True),
    ):
        rejected = await smsby_provider(
            httpx.MockTransport(
                lambda request, status_code=status_code: httpx.Response(
                    status_code, request=request, text="raw provider details"
                )
            )
        ).send_message(phone="+375291234567", message="OTP template", request_id="challenge-8")
        assert rejected.error_category == category
        assert rejected.retryable is retryable
        assert rejected.provider_error_code_sanitized == f"HTTP_{status_code}"


@pytest.mark.asyncio
async def test_smsby_delivery_status_is_normalized_without_webhook() -> None:
    provider = smsby_provider(
        httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                request=request,
                json={"sms_id": 2637396, "sent": 1616407661, "delivered": 1616407673},
            )
        )
    )
    assert await provider.get_delivery_status(message_id="2637396") == SmsDeliveryStatus.DELIVERED


@pytest.mark.asyncio
async def test_router_polls_status_through_the_provider_abstraction() -> None:
    provider = smsby_provider(
        httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                request=request,
                json={"sms_id": 2637396, "status": "DELIVERED"},
            )
        )
    )
    router = SmsRouter([SmsProviderRoute(provider)])
    assert (
        await router.get_delivery_status(provider="smsby", message_id="2637396")
        == SmsDeliveryStatus.DELIVERED
    )


@pytest.mark.asyncio
async def test_smsby_rejects_malformed_success_message_id() -> None:
    provider = smsby_provider(
        httpx.MockTransport(
            lambda request: httpx.Response(200, request=request, json={"sms_id": None})
        )
    )
    rejected = await provider.send_message(
        phone="+375291234567", message="OTP template", request_id="challenge-9"
    )
    assert rejected.accepted is False
    assert rejected.provider_error_code_sanitized == "MALFORMED_SUCCESS_RESPONSE"


@pytest.mark.asyncio
async def test_smsby_ambiguous_request_error_does_not_fallback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.NetworkError("ambiguous", request=request)

    primary = smsby_provider(httpx.MockTransport(handler))
    secondary = StubProvider("secondary", [result("secondary", accepted=True)])
    rejected = await SmsRouter([SmsProviderRoute(primary), SmsProviderRoute(secondary)]).send_otp(
        phone="+375291234567", message="safe", request_id="challenge-10"
    )
    assert rejected.accepted is False
    assert rejected.error_category == SmsErrorCategory.UNKNOWN
    assert secondary.calls == []


def test_smsby_configuration_is_fail_closed_outside_local_environments() -> None:
    from app.core.config import AppEnvironment, Settings

    staging = Settings(
        secret_key="staging-secret-that-is-at-least-32-characters",
        env=AppEnvironment.STAGING,
        sms_provider="fake",
        fake_payment_webhook_secret="test-only-fake-payment-webhook-secret",
    )
    ready, reason = sms_configuration_readiness(staging)
    assert ready is False
    assert "staging" in reason


def test_smsby_requires_credentials_when_explicitly_selected() -> None:
    from app.core.config import Settings

    settings = Settings(
        secret_key="development-secret-that-is-at-least-32-characters",
        sms_provider="smsby",
        fake_payment_webhook_secret="test-only-fake-payment-webhook-secret",
    )
    ready, reason = sms_configuration_readiness(settings)
    assert ready is False
    assert "BACKEND_SMSBY_API_KEY" in reason
