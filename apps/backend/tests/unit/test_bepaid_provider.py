import base64
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest

from app.core.config import Settings
from app.integrations.payment_provider.base import (
    PaymentStatusExpectation,
    ProviderOperationOutcome,
    ProviderOperationState,
    ProviderPaymentState,
)
from app.integrations.payment_provider.bepaid import BePaidPaymentProvider
from app.integrations.payment_provider.errors import (
    ProviderAuthenticationError,
    ProviderCapabilityError,
    ProviderProtocolError,
    ProviderTimeoutError,
    ProviderValidationError,
)
from app.integrations.payment_provider.factory import get_payment_provider_for_account
from app.integrations.payment_provider.http import PaymentHttpClient
from app.modules.payment_accounts.credentials import (
    BePaidCredentials,
    InMemoryPaymentCredentialResolver,
    PaymentProviderCredentials,
)
from app.modules.payment_accounts.errors import PaymentCredentialUnavailable
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)

SHOP_ID = "sandbox-shop-123"
SECRET_KEY = "sandbox-secret-that-must-not-leak"
PUBLIC_KEY = "test-only-public-key"
PAYMENT_ID = "7ed9e8cc-170f-4e7d-bdbf-cbe66f82be10"
TOKEN = "checkout-token-123"
REDIRECT_URL = "https://checkout.bepaid.by/v2/checkout?token=checkout-token-123"


def bepaid_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "secret_key": "test-secret-key-that-is-at-least-32-characters",
        "env": "test",
        "payment_provider": "bepaid",
        "payment_provider_mode": "sandbox",
        "allow_fake_payment_provider": False,
        "payment_return_base_url": "https://app.example.test/payments/return?source=app",
        "payment_webhook_base_url": "https://api.example.test/api/v1/payments/webhooks",
        "bepaid_sandbox_shop_id": SHOP_ID,
        "bepaid_sandbox_secret_key": SECRET_KEY,
        "bepaid_sandbox_public_key": PUBLIC_KEY,
    }
    values.update(overrides)
    return Settings(**values)


def account(**overrides: object) -> PaymentProviderAccount:
    values: dict[str, object] = {
        "id": uuid4(),
        "company_id": uuid4(),
        "provider": "bepaid",
        "provider_mode": PaymentProviderAccountMode.SANDBOX,
        "external_merchant_id": SHOP_ID,
        "credential_reference": "bepaid/sandbox/test",
        "status": PaymentProviderAccountStatus.ACTIVE,
        "is_default": True,
    }
    values.update(overrides)
    return PaymentProviderAccount(**values)


def credentials() -> BePaidCredentials:
    return BePaidCredentials(
        shop_id=SHOP_ID,
        secret_key=SECRET_KEY,
        webhook_public_key=PUBLIC_KEY,
    )


def expected() -> PaymentStatusExpectation:
    return PaymentStatusExpectation(payment_id=PAYMENT_ID, amount_minor=1000, currency="BYN")


def checkout_status(
    *,
    status: str = "incomplete",
    finished: bool = False,
    expired: bool = False,
    amount: int = 1000,
    currency: str = "BYN",
    tracking_id: str = PAYMENT_ID,
    test: bool = True,
    shop_id: str = SHOP_ID,
    authorization_status: str | None = None,
) -> dict[str, object]:
    gateway_response: dict[str, object] = {}
    if authorization_status is not None:
        gateway_response["authorization"] = {
            "uid": "a9bb2a8d-0a4d-4014-ad67-08c44b782d12",
            "status": authorization_status,
            "amount": amount,
            "currency": currency,
        }
    return {
        "checkout": {
            "token": TOKEN,
            "shop_id": shop_id,
            "transaction_type": "authorization",
            "test": test,
            "finished": finished,
            "expired": expired,
            "status": status,
            "gateway_response": gateway_response,
            "order": {
                "amount": amount,
                "currency": currency,
                "tracking_id": tracking_id,
            },
            "card_info": {"number": "4111111111111111", "cvv": "123"},
        }
    }


@pytest.mark.asyncio
async def test_hosted_authorization_request_is_server_owned_and_maps_response() -> None:
    captured: httpx.Request | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured
        captured = request
        return httpx.Response(
            201,
            json={"checkout": {"token": TOKEN, "redirect_url": REDIRECT_URL}},
            headers={"X-Request-ID": "provider-request-1"},
        )

    settings = bepaid_settings()
    expires_at = datetime(2026, 8, 19, 12, 30, tzinfo=UTC)
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(handler)
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        result = await provider.create_authorization(
            payment_id=PAYMENT_ID,
            amount_minor=1000,
            currency="BYN",
            request_id="request-1",
            expires_at=expires_at,
        )

    assert captured is not None
    body = json.loads(captured.content)
    checkout = body["checkout"]
    assert captured.url == "https://checkout.bepaid.by/ctp/api/checkouts"
    assert captured.headers["Content-Type"] == "application/json"
    assert captured.headers["Accept"] == "application/json"
    assert captured.headers["X-API-Version"] == "2"
    assert captured.headers["X-Request-ID"] == "request-1"
    expected_basic = base64.b64encode(f"{SHOP_ID}:{SECRET_KEY}".encode()).decode()
    assert captured.headers["Authorization"] == f"Basic {expected_basic}"
    assert checkout["test"] is True
    assert checkout["transaction_type"] == "authorization"
    assert checkout["attempts"] == 1
    assert checkout["order"] == {
        "amount": 1000,
        "currency": "BYN",
        "description": f"AllWashing authorization {PAYMENT_ID}",
        "tracking_id": PAYMENT_ID,
        "expired_at": "2026-08-19T12:30:00+00:00",
    }
    assert checkout["settings"] == {
        "success_url": "https://app.example.test/payments/return?source=app&result=success",
        "decline_url": "https://app.example.test/payments/return?source=app&result=decline",
        "fail_url": "https://app.example.test/payments/return?source=app&result=fail",
        "cancel_url": "https://app.example.test/payments/return?source=app&result=cancel",
        "notification_url": "https://api.example.test/api/v1/payments/webhooks/bepaid",
        "language": "en",
    }
    assert checkout["payment_method"]["types"] == ["credit_card"]
    assert result.provider_payment_id == TOKEN
    assert result.checkout_url == REDIRECT_URL
    assert result.provider_request_id == "provider-request-1"
    assert result.customer_action_required


@pytest.mark.parametrize(
    "redirect_url",
    [
        "http://checkout.bepaid.by/v2/checkout?token=x",
        "https://evil.example/v2/checkout?token=x",
        "https://checkout.bepaid.by.evil.example/v2/checkout?token=x",
        "https://user@checkout.bepaid.by/v2/checkout?token=x",
    ],
)
@pytest.mark.asyncio
async def test_checkout_redirect_must_be_allowed_https_host(redirect_url: str) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            201, json={"checkout": {"token": TOKEN, "redirect_url": redirect_url}}
        )

    settings = bepaid_settings()
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(handler)
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        with pytest.raises(ProviderProtocolError):
            await provider.create_authorization(
                payment_id=PAYMENT_ID,
                amount_minor=1000,
                currency="BYN",
                request_id="request-redirect",
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )


@pytest.mark.asyncio
async def test_authentication_error_is_safe() -> None:
    settings = bepaid_settings()
    async with PaymentHttpClient(
        settings=settings,
        transport=httpx.MockTransport(lambda _: httpx.Response(401, json={"message": "raw"})),
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        with pytest.raises(ProviderAuthenticationError, match="temporarily unavailable") as error:
            await provider.create_authorization(
                payment_id=PAYMENT_ID,
                amount_minor=1000,
                currency="BYN",
                request_id="request-auth",
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )
    assert "raw" not in repr(error.value)
    assert SECRET_KEY not in repr(error.value)


@pytest.mark.asyncio
async def test_timeout_is_ambiguous_not_retried_and_does_not_log_authorization(
    capsys: pytest.CaptureFixture[str],
) -> None:
    attempts = 0

    def timeout(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("timed out after submission", request=request)

    settings = bepaid_settings(payment_max_retries=5)
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(timeout)
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        with pytest.raises(ProviderTimeoutError) as error:
            await provider.create_authorization(
                payment_id=PAYMENT_ID,
                amount_minor=1000,
                currency="BYN",
                request_id="request-timeout",
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )
    assert error.value.ambiguous
    assert attempts == 1
    output = capsys.readouterr().out + capsys.readouterr().err
    assert SECRET_KEY not in output
    assert "Authorization" not in output


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(201, content=b"not-json", headers={"Content-Type": "application/json"}),
        httpx.Response(201, text="<html>error</html>", headers={"Content-Type": "text/html"}),
        httpx.Response(201, json={"checkout": {"redirect_url": REDIRECT_URL}}),
    ],
)
@pytest.mark.asyncio
async def test_malformed_or_unexpected_checkout_response_is_rejected(
    response: httpx.Response,
) -> None:
    settings = bepaid_settings()
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(lambda _: response)
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        with pytest.raises(ProviderProtocolError):
            await provider.create_authorization(
                payment_id=PAYMENT_ID,
                amount_minor=1000,
                currency="BYN",
                request_id="request-malformed",
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )


@pytest.mark.parametrize(
    ("payload", "expected_state"),
    [
        (checkout_status(), ProviderPaymentState.CUSTOMER_ACTION_REQUIRED),
        (
            checkout_status(status="successful", finished=True, authorization_status="successful"),
            ProviderPaymentState.AUTHORIZED,
        ),
        (checkout_status(status="failed", finished=True), ProviderPaymentState.FAILED),
        (
            checkout_status(status="incomplete", finished=False, expired=True),
            ProviderPaymentState.EXPIRED,
        ),
        (checkout_status(status="future_status", finished=True), ProviderPaymentState.UNKNOWN),
    ],
)
@pytest.mark.asyncio
async def test_checkout_status_is_normalized_without_retaining_card_data(
    payload: dict[str, object], expected_state: ProviderPaymentState
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url == f"https://checkout.bepaid.by/ctp/api/checkouts/{TOKEN}"
        assert request.headers["X-API-Version"] == "2"
        return httpx.Response(200, json=payload)

    settings = bepaid_settings()
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(handler)
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        result = await provider.get_payment_status(
            provider_payment_id=TOKEN,
            request_id="status-request",
            expectation=expected(),
        )
    assert result.status == expected_state
    assert "4111111111111111" not in repr(result)
    assert "cvv" not in repr(result).lower()


@pytest.mark.parametrize(
    "payload",
    [
        checkout_status(amount=1001),
        checkout_status(currency="USD"),
        checkout_status(tracking_id="another-payment"),
        checkout_status(test=False),
        checkout_status(shop_id="another-shop"),
    ],
)
@pytest.mark.asyncio
async def test_checkout_status_mismatches_are_rejected(payload: dict[str, object]) -> None:
    settings = bepaid_settings()
    async with PaymentHttpClient(
        settings=settings,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        with pytest.raises(ProviderValidationError):
            await provider.get_payment_status(
                provider_payment_id=TOKEN,
                request_id="status-mismatch",
                expectation=expected(),
            )


@pytest.mark.asyncio
async def test_transaction_uid_status_uses_gateway_v3_and_normalizes_success() -> None:
    transaction_id = "a9bb2a8d-0a4d-4014-ad67-08c44b782d12"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == f"https://gateway.bepaid.by/transactions/{transaction_id}"
        assert request.headers["X-API-Version"] == "3"
        return httpx.Response(
            200,
            json={
                "transaction": {
                    "uid": transaction_id,
                    "type": "authorization",
                    "status": "successful",
                    "amount": 1000,
                    "currency": "BYN",
                    "tracking_id": PAYMENT_ID,
                    "test": True,
                    "credit_card": {"number": "4111111111111111", "cvv": "123"},
                }
            },
        )

    settings = bepaid_settings()
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(handler)
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        result = await provider.get_payment_status(
            provider_payment_id=TOKEN,
            provider_transaction_id=transaction_id,
            request_id="transaction-status",
            expectation=expected(),
        )
    assert result.status == ProviderPaymentState.AUTHORIZED
    assert result.provider_transaction_id == transaction_id
    assert "4111111111111111" not in repr(result)


@pytest.mark.asyncio
async def test_webhook_signature_is_required() -> None:
    provider = BePaidPaymentProvider(
        account=account(), credentials=credentials(), settings=bepaid_settings()
    )
    with pytest.raises(ProviderAuthenticationError):
        provider.verify_and_parse_webhook(b"{}", "signature")


def test_adapter_itself_refuses_production_account_mode() -> None:
    with pytest.raises(ProviderCapabilityError):
        BePaidPaymentProvider(
            account=account(provider_mode=PaymentProviderAccountMode.PRODUCTION),
            credentials=credentials(),
            settings=bepaid_settings(),
        )


@pytest.mark.asyncio
async def test_factory_rejects_wrong_credential_type_or_merchant_identity() -> None:
    settings = bepaid_settings()
    configured_account = account()
    wrong_type = InMemoryPaymentCredentialResolver(
        {configured_account.credential_reference: PaymentProviderCredentials(api_key="safe-test")}
    )
    with pytest.raises(PaymentCredentialUnavailable):
        await get_payment_provider_for_account(configured_account, wrong_type, settings=settings)

    wrong_merchant = InMemoryPaymentCredentialResolver(
        {
            configured_account.credential_reference: BePaidCredentials(
                shop_id="different-shop",
                secret_key="safe-test",
                webhook_public_key=PUBLIC_KEY,
            )
        }
    )
    with pytest.raises(PaymentCredentialUnavailable):
        await get_payment_provider_for_account(
            configured_account, wrong_merchant, settings=settings
        )


AUTHORIZATION_UID = "4298aabd-9547-46fa-a151-66c29489c157"
OPERATION_UID = "52bfc29a-2c2f-408a-a7d5-bd8e84a320a9"
OPERATION_REQUEST_ID = "1b9a57df-c1a0-42c2-8e93-50e36fe4181f"
OPERATION_TRACKING_ID = "3b9f790f-b771-47d7-a759-118698697d50"


def financial_response(
    operation_type: str,
    **overrides: object,
) -> dict[str, object]:
    transaction: dict[str, object] = {
        "uid": OPERATION_UID,
        "type": operation_type,
        "status": "successful",
        "parent_uid": AUTHORIZATION_UID,
        "amount": 1000,
        "currency": "BYN",
        "tracking_id": OPERATION_TRACKING_ID,
        "test": True,
        "code": "S.0000",
        "shop_id": SHOP_ID,
        "credit_card": {"number": "4111111111111111", "cvv": "123"},
    }
    transaction.update(overrides)
    return {"transaction": transaction}


async def perform_financial_operation(provider: BePaidPaymentProvider, operation_type: str):
    arguments = {
        "provider_transaction_id": AUTHORIZATION_UID,
        "amount_minor": 1000,
        "currency": "BYN",
        "tracking_id": OPERATION_TRACKING_ID,
        "request_id": OPERATION_REQUEST_ID,
    }
    if operation_type == "capture":
        return await provider.capture(**arguments)
    return await provider.void_authorization(**arguments)


async def perform_refund(provider: BePaidPaymentProvider):
    return await provider.refund(
        parent_provider_transaction_id=AUTHORIZATION_UID,
        amount_minor=1000,
        currency="BYN",
        tracking_id=OPERATION_TRACKING_ID,
        request_id=OPERATION_REQUEST_ID,
        reason="Customer request",
    )


@pytest.mark.asyncio
async def test_refund_uses_documented_gateway_contract_and_maps_success() -> None:
    captured: httpx.Request | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured
        captured = request
        return httpx.Response(200, json=financial_response("refund"))

    settings = bepaid_settings(payment_max_retries=0)
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(handler)
    ) as client:
        result = await perform_refund(
            BePaidPaymentProvider(
                account=account(), credentials=credentials(), settings=settings, http_client=client
            )
        )

    assert captured is not None
    assert captured.method == "POST"
    assert captured.url == "https://gateway.bepaid.by/transactions/refunds"
    assert captured.headers["X-API-Version"] == "3"
    assert captured.headers["RequestID"] == OPERATION_REQUEST_ID
    expected_basic = base64.b64encode(f"{SHOP_ID}:{SECRET_KEY}".encode()).decode()
    assert captured.headers["Authorization"] == f"Basic {expected_basic}"
    assert json.loads(captured.content) == {
        "request": {
            "parent_uid": AUTHORIZATION_UID,
            "amount": 1000,
            "reason": "Customer request",
        }
    }
    assert result.outcome == ProviderOperationOutcome.SUCCEEDED
    assert result.provider_operation_id == OPERATION_UID
    assert result.refunded_amount_minor == 1000


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("type", "payment"),
        ("parent_uid", "wrong-parent"),
        ("amount", 1001),
        ("currency", "USD"),
        ("test", False),
        ("shop_id", "wrong-shop"),
    ],
)
@pytest.mark.asyncio
async def test_refund_response_identity_mismatch_is_unknown(field: str, bad_value: object) -> None:
    settings = bepaid_settings(payment_max_retries=0)
    async with PaymentHttpClient(
        settings=settings,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json=financial_response("refund", **{field: bad_value}))
        ),
    ) as client:
        result = await perform_refund(
            BePaidPaymentProvider(
                account=account(), credentials=credentials(), settings=settings, http_client=client
            )
        )
    assert result.outcome == ProviderOperationOutcome.UNKNOWN
    assert result.provider_operation_id is None


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"not-json", headers={"Content-Type": "application/json"}),
        httpx.Response(200, json={"transaction": {"status": "successful"}}),
    ],
)
@pytest.mark.asyncio
async def test_malformed_refund_response_is_unknown(response: httpx.Response) -> None:
    settings = bepaid_settings(payment_max_retries=0)
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(lambda _: response)
    ) as client:
        result = await perform_refund(
            BePaidPaymentProvider(
                account=account(), credentials=credentials(), settings=settings, http_client=client
            )
        )
    assert result.outcome == ProviderOperationOutcome.UNKNOWN


@pytest.mark.parametrize("http_rejection", [False, True])
@pytest.mark.asyncio
async def test_refund_definitive_rejection_is_mapped_safely(http_rejection: bool) -> None:
    response = (
        httpx.Response(409, json={"message": "transaction can't be refunded"})
        if http_rejection
        else httpx.Response(200, json=financial_response("refund", status="failed", code="F.0105"))
    )
    settings = bepaid_settings(payment_max_retries=0)
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(lambda _: response)
    ) as client:
        result = await perform_refund(
            BePaidPaymentProvider(
                account=account(), credentials=credentials(), settings=settings, http_client=client
            )
        )
    assert result.outcome == ProviderOperationOutcome.REJECTED
    assert "can't be refunded" not in repr(result)


@pytest.mark.asyncio
async def test_refund_timeout_is_unknown_and_reuses_request_id(capsys) -> None:
    request_ids: list[str] = []

    def timeout(request: httpx.Request) -> httpx.Response:
        request_ids.append(request.headers["RequestID"])
        raise httpx.ReadTimeout("response lost", request=request)

    settings = bepaid_settings(payment_max_retries=2)
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(timeout)
    ) as client:
        result = await perform_refund(
            BePaidPaymentProvider(
                account=account(), credentials=credentials(), settings=settings, http_client=client
            )
        )
    assert result.outcome == ProviderOperationOutcome.UNKNOWN
    assert request_ids == [OPERATION_REQUEST_ID] * 3
    output = capsys.readouterr().out
    assert SECRET_KEY not in output
    assert "Authorization" not in output


@pytest.mark.parametrize("operation_type", ["capture", "void"])
@pytest.mark.asyncio
async def test_financial_operation_uses_documented_gateway_contract(
    operation_type: str,
) -> None:
    captured: httpx.Request | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured
        captured = request
        return httpx.Response(
            200,
            json=financial_response(operation_type),
            headers={"X-Request-ID": "provider-correlation"},
        )

    settings = bepaid_settings(payment_max_retries=0)
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(handler)
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        result = await perform_financial_operation(provider, operation_type)

    assert captured is not None
    assert captured.method == "POST"
    assert captured.url == f"https://gateway.bepaid.by/transactions/{operation_type}s"
    assert captured.headers["X-API-Version"] == "3"
    assert captured.headers["RequestID"] == OPERATION_REQUEST_ID
    assert "Idempotency-Key" not in captured.headers
    expected_basic = base64.b64encode(f"{SHOP_ID}:{SECRET_KEY}".encode()).decode()
    assert captured.headers["Authorization"] == f"Basic {expected_basic}"
    assert json.loads(captured.content) == {
        "request": {
            "parent_uid": AUTHORIZATION_UID,
            "amount": 1000,
            "tracking_id": OPERATION_TRACKING_ID,
        }
    }
    assert result.outcome == ProviderOperationOutcome.SUCCEEDED
    assert result.success
    assert result.provider_operation_id == OPERATION_UID
    assert result.provider_status == "successful"
    assert result.code == "S.0000"
    assert "4111111111111111" not in repr(result)


@pytest.mark.parametrize("operation_type", ["capture", "void"])
@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("type", "payment"),
        ("parent_uid", "different-authorization"),
        ("amount", 1001),
        ("currency", "USD"),
        ("tracking_id", "different-operation"),
        ("test", False),
        ("shop_id", "different-shop"),
    ],
)
@pytest.mark.asyncio
async def test_financial_operation_rejects_response_identity_mismatch(
    operation_type: str, field: str, bad_value: object
) -> None:
    settings = bepaid_settings(payment_max_retries=0)
    async with PaymentHttpClient(
        settings=settings,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json=financial_response(operation_type, **{field: bad_value})
            )
        ),
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        with pytest.raises(ProviderValidationError):
            await perform_financial_operation(provider, operation_type)


@pytest.mark.parametrize("operation_type", ["capture", "void"])
@pytest.mark.asyncio
async def test_financial_operation_maps_decline_without_exposing_raw_response(
    operation_type: str,
) -> None:
    settings = bepaid_settings(payment_max_retries=0)
    payload = financial_response(
        operation_type,
        status="failed",
        code="F.3001",
        credit_card={"number": "SENSITIVE"},
    )
    async with PaymentHttpClient(
        settings=settings,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        result = await perform_financial_operation(provider, operation_type)
    assert result.outcome == ProviderOperationOutcome.REJECTED
    assert result.code == "F.3001"
    assert "SENSITIVE" not in repr(result)


@pytest.mark.parametrize("operation_type", ["capture", "void"])
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"not-json", headers={"Content-Type": "application/json"}),
        httpx.Response(200, json={"transaction": {"status": "successful"}}),
    ],
)
@pytest.mark.asyncio
async def test_malformed_financial_response_is_unknown(
    operation_type: str, response: httpx.Response
) -> None:
    settings = bepaid_settings(payment_max_retries=0)
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(lambda _: response)
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        result = await perform_financial_operation(provider, operation_type)
    assert result.outcome == ProviderOperationOutcome.UNKNOWN
    assert result.code == "provider_protocol_error"


@pytest.mark.parametrize("operation_type", ["capture", "void"])
@pytest.mark.asyncio
async def test_financial_timeout_is_unknown_and_retries_same_request_id(
    operation_type: str,
) -> None:
    request_ids: list[str] = []

    def timeout(request: httpx.Request) -> httpx.Response:
        request_ids.append(request.headers["RequestID"])
        raise httpx.ReadTimeout("ambiguous", request=request)

    settings = bepaid_settings(payment_max_retries=2)
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(timeout)
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        result = await perform_financial_operation(provider, operation_type)
    assert result.outcome == ProviderOperationOutcome.UNKNOWN
    assert result.code == "provider_timeout"
    assert request_ids == [OPERATION_REQUEST_ID] * 3


@pytest.mark.parametrize("operation_type", ["capture", "void"])
@pytest.mark.asyncio
async def test_financial_authentication_failure_is_mapped_safely(
    operation_type: str,
) -> None:
    settings = bepaid_settings(payment_max_retries=0)
    async with PaymentHttpClient(
        settings=settings,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(401, json={"message": "raw provider details"})
        ),
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        with pytest.raises(ProviderAuthenticationError) as error:
            await perform_financial_operation(provider, operation_type)
    assert "raw provider details" not in repr(error.value)
    assert SECRET_KEY not in repr(error.value)


@pytest.mark.parametrize("operation_type", ["capture", "void"])
@pytest.mark.parametrize(
    ("provider_status", "expected_state"),
    [
        ("successful", ProviderOperationState.SUCCESSFUL),
        ("failed", ProviderOperationState.FAILED),
        ("incomplete", ProviderOperationState.INCOMPLETE),
        ("future-status", ProviderOperationState.UNKNOWN),
    ],
)
@pytest.mark.asyncio
async def test_operation_uid_query_returns_only_normalized_facts(
    operation_type: str,
    provider_status: str,
    expected_state: ProviderOperationState,
) -> None:
    captured: httpx.Request | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured
        captured = request
        return httpx.Response(
            200,
            json=financial_response(
                operation_type,
                status=provider_status,
                credit_card={"number": "SENSITIVE-CARD", "token": "SENSITIVE-TOKEN"},
            ),
        )

    settings = bepaid_settings(payment_max_retries=0)
    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(handler)
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        result = await provider.query_operation_by_uid(
            provider_operation_id=OPERATION_UID,
            request_id=OPERATION_REQUEST_ID,
        )

    assert captured is not None
    assert captured.method == "GET"
    assert captured.url == f"https://gateway.bepaid.by/transactions/{OPERATION_UID}"
    assert "RequestID" not in captured.headers
    expected_basic = base64.b64encode(f"{SHOP_ID}:{SECRET_KEY}".encode()).decode()
    assert captured.headers["Authorization"] == f"Basic {expected_basic}"
    assert result is not None
    assert result.status == expected_state
    assert result.operation_type == operation_type
    assert result.parent_uid == AUTHORIZATION_UID
    assert result.amount_minor == 1000
    assert result.currency == "BYN"
    assert result.test is True
    assert result.merchant_id == SHOP_ID
    assert "SENSITIVE" not in repr(result)
    assert SECRET_KEY not in repr(result)


@pytest.mark.asyncio
async def test_tracking_query_normalizes_every_result_without_selecting_first() -> None:
    first = financial_response("payment")["transaction"]
    second = financial_response("capture", uid="second-operation")["transaction"]
    settings = bepaid_settings(payment_max_retries=0)
    captured: httpx.Request | None = None

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured
        captured = request
        return httpx.Response(200, json={"transactions": [first, second]})

    async with PaymentHttpClient(
        settings=settings, transport=httpx.MockTransport(handler)
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        results = await provider.query_operations_by_tracking_id(
            tracking_id=OPERATION_TRACKING_ID,
            request_id=OPERATION_REQUEST_ID,
        )

    assert captured is not None
    assert captured.url == (
        f"https://gateway.bepaid.by/v2/transactions/tracking_id/{OPERATION_TRACKING_ID}"
    )
    assert [item.operation_type for item in results] == ["payment", "capture"]
    assert [item.provider_operation_id for item in results] == [OPERATION_UID, "second-operation"]


@pytest.mark.parametrize("lookup", ["uid", "tracking"])
@pytest.mark.asyncio
async def test_operation_query_maps_not_found_to_empty_result(lookup: str) -> None:
    settings = bepaid_settings(payment_max_retries=0)
    async with PaymentHttpClient(
        settings=settings,
        transport=httpx.MockTransport(lambda _: httpx.Response(404, json={})),
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        if lookup == "uid":
            result = await provider.query_operation_by_uid(
                provider_operation_id=OPERATION_UID,
                request_id=OPERATION_REQUEST_ID,
            )
            assert result is None
        else:
            results = await provider.query_operations_by_tracking_id(
                tracking_id=OPERATION_TRACKING_ID,
                request_id=OPERATION_REQUEST_ID,
            )
            assert results == ()


@pytest.mark.parametrize(
    "transaction",
    [
        {},
        financial_response("capture", amount=True)["transaction"],
        financial_response("capture", parent_uid=None)["transaction"],
        financial_response("capture", test="true")["transaction"],
    ],
)
@pytest.mark.asyncio
async def test_operation_query_rejects_malformed_response(transaction: object) -> None:
    settings = bepaid_settings(payment_max_retries=0)
    async with PaymentHttpClient(
        settings=settings,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"transaction": transaction})
        ),
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        with pytest.raises(ProviderProtocolError):
            await provider.query_operation_by_uid(
                provider_operation_id=OPERATION_UID,
                request_id=OPERATION_REQUEST_ID,
            )


@pytest.mark.asyncio
async def test_uid_query_rejects_a_different_returned_uid() -> None:
    settings = bepaid_settings(payment_max_retries=0)
    payload = financial_response("capture", uid="different-operation")
    async with PaymentHttpClient(
        settings=settings,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
    ) as client:
        provider = BePaidPaymentProvider(
            account=account(), credentials=credentials(), settings=settings, http_client=client
        )
        with pytest.raises(ProviderValidationError):
            await provider.query_operation_by_uid(
                provider_operation_id=OPERATION_UID,
                request_id=OPERATION_REQUEST_ID,
            )
