import base64
import binascii
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.core.config import PaymentProviderMode, Settings
from app.integrations.payment_provider.base import (
    AuthorizationResult,
    CaptureResult,
    PaymentStatusExpectation,
    ProviderOperationOutcome,
    ProviderOperationState,
    ProviderOperationTransaction,
    ProviderPaymentState,
    ProviderPaymentStatus,
    RefundResult,
    VerifiedWebhookEvent,
    VoidResult,
)
from app.integrations.payment_provider.errors import (
    ProviderAuthenticationError,
    ProviderCapabilityError,
    ProviderError,
    ProviderNotFoundError,
    ProviderProtocolError,
    ProviderRejectedError,
    ProviderValidationError,
)
from app.integrations.payment_provider.http import PaymentHttpClient, ProviderHttpResponse
from app.modules.payment_accounts.credentials import BePaidCredentials
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)

BEPAID_CHECKOUT_API_URL = "https://checkout.bepaid.by/ctp/api/checkouts"
BEPAID_GATEWAY_API_URL = "https://gateway.bepaid.by"
BEPAID_CHECKOUT_API_VERSION = "2"
BEPAID_GATEWAY_API_VERSION = "3"
BEPAID_ALLOWED_CHECKOUT_HOSTS = frozenset({"checkout.bepaid.by"})


@dataclass(frozen=True)
class _FinancialOperationResult:
    outcome: ProviderOperationOutcome
    code: str | None = None
    provider_request_id: str | None = None
    provider_operation_id: str | None = None
    provider_status: str | None = None


class BePaidPaymentProvider:
    """Sandbox-only bePaid hosted-checkout authorization adapter."""

    name = "bepaid"

    def __init__(
        self,
        *,
        account: PaymentProviderAccount,
        credentials: BePaidCredentials,
        settings: Settings,
        http_client: PaymentHttpClient | None = None,
    ) -> None:
        if (
            settings.is_production
            or settings.payment_provider_mode != PaymentProviderMode.SANDBOX
            or account.provider_mode != PaymentProviderAccountMode.SANDBOX
            or account.status != PaymentProviderAccountStatus.ACTIVE
        ):
            raise ProviderCapabilityError()
        if account.provider != self.name or account.external_merchant_id != credentials.shop_id:
            raise ProviderValidationError()
        self._account_id = account.id
        self._credentials = credentials
        self._settings = settings
        self._http_client = http_client

    def __repr__(self) -> str:
        return f"BePaidPaymentProvider(account_id={self._account_id!s}, mode=SANDBOX)"

    async def create_authorization(
        self,
        *,
        payment_id: str,
        amount_minor: int,
        currency: str,
        request_id: str,
        expires_at: datetime,
    ) -> AuthorizationResult:
        if amount_minor <= 0 or currency != "BYN" or expires_at.tzinfo is None:
            raise ProviderValidationError()
        response = await self._request(
            "POST",
            BEPAID_CHECKOUT_API_URL,
            request_id=request_id,
            headers=self._headers(BEPAID_CHECKOUT_API_VERSION),
            json_body={
                "checkout": {
                    "test": True,
                    "transaction_type": "authorization",
                    "attempts": 1,
                    "order": {
                        "amount": amount_minor,
                        "currency": currency,
                        "description": f"AllWashing authorization {payment_id}",
                        "tracking_id": payment_id,
                        "expired_at": expires_at.astimezone(UTC).isoformat(timespec="seconds"),
                    },
                    "settings": self._callback_settings(),
                    "payment_method": {
                        "types": ["credit_card"],
                        "excluded_brands": ["apple_pay", "google_pay", "samsung_pay"],
                    },
                }
            },
        )
        checkout = self._object(response.payload, "checkout", response.provider_request_id)
        token = self._required_string(checkout, "token", response.provider_request_id)
        redirect_url = self._required_string(checkout, "redirect_url", response.provider_request_id)
        self._validate_checkout_url(redirect_url, response.provider_request_id)
        return AuthorizationResult(
            provider_payment_id=token,
            checkout_url=redirect_url,
            provider_request_id=response.provider_request_id,
            provider_account_id=self._credentials.shop_id,
            customer_action_required=True,
        )

    async def get_payment_status(
        self,
        *,
        provider_payment_id: str,
        request_id: str,
        expectation: PaymentStatusExpectation | None = None,
        provider_transaction_id: str | None = None,
    ) -> ProviderPaymentStatus:
        if expectation is None:
            raise ProviderValidationError()
        if provider_transaction_id is not None:
            response = await self._request(
                "GET",
                f"{BEPAID_GATEWAY_API_URL}/transactions/{quote(provider_transaction_id, safe='')}",
                request_id=request_id,
                headers=self._headers(BEPAID_GATEWAY_API_VERSION),
            )
            return self._normalize_transaction_status(
                response,
                checkout_token=provider_payment_id,
                expected_transaction_id=provider_transaction_id,
                expectation=expectation,
            )
        response = await self._request(
            "GET",
            f"{BEPAID_CHECKOUT_API_URL}/{quote(provider_payment_id, safe='')}",
            request_id=request_id,
            headers=self._headers(BEPAID_CHECKOUT_API_VERSION),
        )
        return self._normalize_checkout_status(
            response,
            checkout_token=provider_payment_id,
            expectation=expectation,
        )

    async def query_operation_by_uid(
        self, *, provider_operation_id: str, request_id: str
    ) -> ProviderOperationTransaction | None:
        if not provider_operation_id or not request_id:
            raise ProviderValidationError()
        try:
            response = await self._request(
                "GET",
                f"{BEPAID_GATEWAY_API_URL}/transactions/{quote(provider_operation_id, safe='')}",
                request_id=request_id,
                headers=self._headers(BEPAID_GATEWAY_API_VERSION),
            )
        except ProviderNotFoundError:
            return None
        transaction = self._object(response.payload, "transaction", response.provider_request_id)
        normalized = self._normalize_operation_transaction(
            transaction, response.provider_request_id
        )
        if normalized.provider_operation_id != provider_operation_id:
            raise ProviderValidationError(provider_request_id=response.provider_request_id)
        return normalized

    async def query_operations_by_tracking_id(
        self, *, tracking_id: str, request_id: str
    ) -> tuple[ProviderOperationTransaction, ...]:
        if not tracking_id or not request_id:
            raise ProviderValidationError()
        try:
            response = await self._request(
                "GET",
                f"{BEPAID_GATEWAY_API_URL}/v2/transactions/tracking_id/"
                f"{quote(tracking_id, safe='')}",
                request_id=request_id,
                headers=self._headers(BEPAID_GATEWAY_API_VERSION),
            )
        except ProviderNotFoundError:
            return ()
        raw_transactions = response.payload.get("transactions")
        if raw_transactions is None:
            raw_transactions = response.payload.get("transaction")
        if isinstance(raw_transactions, dict):
            values = [raw_transactions]
        elif isinstance(raw_transactions, list) and len(raw_transactions) <= 10:
            values = raw_transactions
        else:
            raise ProviderProtocolError(provider_request_id=response.provider_request_id)
        if not all(isinstance(value, dict) for value in values):
            raise ProviderProtocolError(provider_request_id=response.provider_request_id)
        return tuple(
            self._normalize_operation_transaction(value, response.provider_request_id)
            for value in values
        )

    async def capture(
        self,
        *,
        provider_transaction_id: str,
        amount_minor: int,
        currency: str,
        tracking_id: str,
        request_id: str,
    ) -> CaptureResult:
        result = await self._execute_financial_operation(
            operation_type="capture",
            provider_transaction_id=provider_transaction_id,
            amount_minor=amount_minor,
            currency=currency,
            tracking_id=tracking_id,
            request_id=request_id,
        )
        return CaptureResult(
            outcome=result.outcome,
            code=result.code,
            provider_request_id=result.provider_request_id,
            provider_operation_id=result.provider_operation_id,
            provider_status=result.provider_status,
            captured_amount_minor=(
                amount_minor if result.outcome == ProviderOperationOutcome.SUCCEEDED else None
            ),
        )

    async def void_authorization(
        self,
        *,
        provider_transaction_id: str,
        amount_minor: int,
        currency: str,
        tracking_id: str,
        request_id: str,
    ) -> VoidResult:
        result = await self._execute_financial_operation(
            operation_type="void",
            provider_transaction_id=provider_transaction_id,
            amount_minor=amount_minor,
            currency=currency,
            tracking_id=tracking_id,
            request_id=request_id,
        )
        return VoidResult(
            outcome=result.outcome,
            code=result.code,
            provider_request_id=result.provider_request_id,
            provider_operation_id=result.provider_operation_id,
            provider_status=result.provider_status,
            voided_amount_minor=(
                amount_minor if result.outcome == ProviderOperationOutcome.SUCCEEDED else None
            ),
        )

    async def refund(
        self,
        *,
        parent_provider_transaction_id: str,
        amount_minor: int,
        currency: str,
        tracking_id: str,
        request_id: str,
        reason: str,
    ) -> RefundResult:
        if currency != "BYN" or not reason or len(reason) > 255:
            raise ProviderValidationError()
        result = await self._execute_financial_operation(
            operation_type="refund",
            provider_transaction_id=parent_provider_transaction_id,
            amount_minor=amount_minor,
            currency=currency,
            tracking_id=tracking_id,
            request_id=request_id,
            reason=reason,
        )
        return RefundResult(
            outcome=result.outcome,
            code=result.code,
            provider_request_id=result.provider_request_id,
            provider_operation_id=result.provider_operation_id,
            provider_status=result.provider_status,
            refunded_amount_minor=(
                amount_minor if result.outcome == ProviderOperationOutcome.SUCCEEDED else None
            ),
        )

    def verify_and_parse_webhook(self, raw_body: bytes, signature: str) -> VerifiedWebhookEvent:
        self._verify_content_signature(raw_body, signature)
        try:
            decoded = json.loads(raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderProtocolError() from exc
        if not isinstance(decoded, dict):
            raise ProviderProtocolError()
        transaction = self._object(decoded, "transaction", None)
        uid = self._required_string(transaction, "uid", None)
        transaction_type = self._required_string(transaction, "type", None)
        status = self._required_string(transaction, "status", None)
        tracking_id = self._required_string(transaction, "tracking_id", None)
        currency = self._required_string(transaction, "currency", None)
        amount = transaction.get("amount")
        test = transaction.get("test")
        if not isinstance(amount, int) or isinstance(amount, bool) or not isinstance(test, bool):
            raise ProviderProtocolError()
        status_event = {
            "successful": "succeeded",
            "failed": "failed",
            "incomplete": "incomplete",
        }.get(status, "unknown")
        event_id = (
            "bepaid:"
            + hashlib.sha256(str(self._account_id).encode("ascii") + b":" + raw_body).hexdigest()
        )
        return VerifiedWebhookEvent(
            provider_event_id=event_id,
            provider_payment_id=uid,
            event_type=f"{transaction_type}.{status_event}",
            amount_minor=amount,
            currency=currency,
            provider_account_id=self._credentials.shop_id,
            payload=decoded,
            provider_transaction_id=uid,
            tracking_id=tracking_id,
            provider_status=status,
            test=test,
        )

    def _verify_content_signature(self, raw_body: bytes, signature: str) -> None:
        if not signature:
            raise ProviderAuthenticationError()
        try:
            signature_bytes = base64.b64decode(signature, validate=True)
            key_data = self._credentials.webhook_public_key.strip().encode("ascii")
            if b"-----BEGIN" in key_data:
                public_key = serialization.load_pem_public_key(key_data)
            else:
                public_key = serialization.load_der_public_key(
                    base64.b64decode(key_data, validate=True)
                )
            if not isinstance(public_key, rsa.RSAPublicKey):
                raise TypeError
            public_key.verify(signature_bytes, raw_body, padding.PKCS1v15(), hashes.SHA256())
        except (
            InvalidSignature,
            UnsupportedAlgorithm,
            ValueError,
            TypeError,
            binascii.Error,
            UnicodeEncodeError,
        ) as exc:
            raise ProviderAuthenticationError() from exc

    async def _execute_financial_operation(
        self,
        *,
        operation_type: str,
        provider_transaction_id: str,
        amount_minor: int,
        currency: str,
        tracking_id: str,
        request_id: str,
        reason: str | None = None,
    ) -> "_FinancialOperationResult":
        if (
            operation_type not in {"capture", "void", "refund"}
            or not provider_transaction_id
            or amount_minor <= 0
            or len(currency) != 3
            or not tracking_id
            or not request_id
            or (operation_type == "refund" and not reason)
        ):
            raise ProviderValidationError()
        request_data: dict[str, object] = {
            "parent_uid": provider_transaction_id,
            "amount": amount_minor,
        }
        if operation_type == "refund":
            request_data["reason"] = reason or ""
        else:
            request_data["tracking_id"] = tracking_id
        try:
            response = await self._request(
                "POST",
                f"{BEPAID_GATEWAY_API_URL}/transactions/{operation_type}s",
                request_id=request_id,
                headers=self._headers(BEPAID_GATEWAY_API_VERSION),
                json_body={"request": request_data},
                idempotency_key=request_id,
                idempotency_header="RequestID",
            )
        except (ProviderRejectedError, ProviderValidationError) as exc:
            return _FinancialOperationResult(
                outcome=ProviderOperationOutcome.REJECTED,
                code=exc.code,
                provider_request_id=exc.provider_request_id,
            )
        except ProviderError as exc:
            if not exc.ambiguous and operation_type != "refund":
                raise
            return _FinancialOperationResult(
                outcome=ProviderOperationOutcome.UNKNOWN,
                code=exc.code,
                provider_request_id=exc.provider_request_id,
            )
        try:
            return self._normalize_financial_operation(
                response,
                operation_type=operation_type,
                provider_transaction_id=provider_transaction_id,
                amount_minor=amount_minor,
                currency=currency,
                tracking_id=tracking_id,
            )
        except ProviderError as exc:
            if not exc.ambiguous and operation_type != "refund":
                raise
            return _FinancialOperationResult(
                outcome=ProviderOperationOutcome.UNKNOWN,
                code=exc.code,
                provider_request_id=exc.provider_request_id,
            )

    async def _request(
        self,
        method: str,
        url: str,
        *,
        request_id: str,
        headers: Mapping[str, str],
        json_body: Mapping[str, object] | None = None,
        idempotency_key: str | None = None,
        idempotency_header: str = "Idempotency-Key",
    ) -> ProviderHttpResponse:
        if self._http_client is not None:
            return await self._http_client.request(
                method,
                url,
                request_id=request_id,
                headers=headers,
                json_body=json_body,
                idempotency_key=idempotency_key,
                idempotency_header=idempotency_header,
            )
        async with PaymentHttpClient(settings=self._settings) as client:
            return await client.request(
                method,
                url,
                request_id=request_id,
                headers=headers,
                json_body=json_body,
                idempotency_key=idempotency_key,
                idempotency_header=idempotency_header,
            )

    def _normalize_financial_operation(
        self,
        response: ProviderHttpResponse,
        *,
        operation_type: str,
        provider_transaction_id: str,
        amount_minor: int,
        currency: str,
        tracking_id: str,
    ) -> "_FinancialOperationResult":
        transaction = self._object(response.payload, "transaction", response.provider_request_id)
        operation_id = self._required_string(transaction, "uid", response.provider_request_id)
        provider_status = self._required_string(transaction, "status", response.provider_request_id)
        response_amount = transaction.get("amount")
        if (
            not isinstance(response_amount, int)
            or isinstance(response_amount, bool)
            or transaction.get("type") != operation_type
            or transaction.get("parent_uid") != provider_transaction_id
            or response_amount != amount_minor
            or transaction.get("currency") != currency
            or (operation_type != "refund" and transaction.get("tracking_id") != tracking_id)
            or transaction.get("test") is not True
        ):
            raise ProviderValidationError(provider_request_id=response.provider_request_id)
        response_shop_id = transaction.get("shop_id")
        if response_shop_id is not None and str(response_shop_id) != self._credentials.shop_id:
            raise ProviderValidationError(provider_request_id=response.provider_request_id)
        outcome = {
            "successful": ProviderOperationOutcome.SUCCEEDED,
            "failed": ProviderOperationOutcome.REJECTED,
        }.get(provider_status, ProviderOperationOutcome.UNKNOWN)
        code = transaction.get("code")
        return _FinancialOperationResult(
            outcome=outcome,
            code=code[:80] if isinstance(code, str) else None,
            provider_request_id=response.provider_request_id,
            provider_operation_id=operation_id,
            provider_status=provider_status[:40],
        )

    def _normalize_operation_transaction(
        self,
        transaction: Mapping[str, Any],
        provider_request_id: str | None,
    ) -> ProviderOperationTransaction:
        operation_id = self._required_string(transaction, "uid", provider_request_id)
        operation_type = self._required_string(transaction, "type", provider_request_id)
        provider_status = self._required_string(transaction, "status", provider_request_id)
        tracking_id = self._required_string(transaction, "tracking_id", provider_request_id)
        parent_uid = self._required_string(transaction, "parent_uid", provider_request_id)
        currency = self._required_string(transaction, "currency", provider_request_id)
        amount = transaction.get("amount")
        test = transaction.get("test")
        if (
            not isinstance(amount, int)
            or isinstance(amount, bool)
            or amount <= 0
            or len(currency) != 3
            or not isinstance(test, bool)
        ):
            raise ProviderProtocolError(provider_request_id=provider_request_id)
        merchant = transaction.get("shop_id")
        if merchant is not None and not isinstance(merchant, (str, int)):
            raise ProviderProtocolError(provider_request_id=provider_request_id)
        status = {
            "successful": ProviderOperationState.SUCCESSFUL,
            "failed": ProviderOperationState.FAILED,
            "incomplete": ProviderOperationState.INCOMPLETE,
        }.get(provider_status, ProviderOperationState.UNKNOWN)
        return ProviderOperationTransaction(
            provider_operation_id=operation_id,
            operation_type=operation_type,
            status=status,
            tracking_id=tracking_id,
            parent_uid=parent_uid,
            amount_minor=amount,
            currency=currency,
            test=test,
            merchant_id=str(merchant) if merchant is not None else None,
        )

    def _headers(self, api_version: str) -> dict[str, str]:
        raw_credentials = (
            f"{self._credentials.shop_id}:{self._credentials.secret_key.get_secret_value()}"
        ).encode()
        authorization = base64.b64encode(raw_credentials).decode("ascii")
        return {
            "Authorization": f"Basic {authorization}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-API-Version": api_version,
        }

    def _callback_settings(self) -> dict[str, object]:
        return_base = self._required_config_url(self._settings.payment_return_base_url)
        webhook_base = self._required_config_url(self._settings.payment_webhook_base_url)
        return {
            "success_url": self._result_url(return_base, "success"),
            "decline_url": self._result_url(return_base, "decline"),
            "fail_url": self._result_url(return_base, "fail"),
            "cancel_url": self._result_url(return_base, "cancel"),
            "notification_url": self._append_path(webhook_base, "bepaid"),
            "language": "en",
        }

    @staticmethod
    def _required_config_url(value: object | None) -> str:
        if value is None:
            raise ProviderValidationError()
        return str(value)

    @staticmethod
    def _result_url(base: str, result: str) -> str:
        parsed = urlsplit(base)
        query = parse_qsl(parsed.query, keep_blank_values=True)
        query.append(("result", result))
        return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))

    @staticmethod
    def _append_path(base: str, segment: str) -> str:
        parsed = urlsplit(base)
        path = f"{parsed.path.rstrip('/')}/{segment}"
        return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))

    @staticmethod
    def _validate_checkout_url(url: str, provider_request_id: str | None) -> None:
        parsed = urlsplit(url)
        try:
            invalid_port = parsed.port not in {None, 443}
        except ValueError as exc:
            raise ProviderProtocolError(provider_request_id=provider_request_id) from exc
        if (
            parsed.scheme != "https"
            or parsed.hostname not in BEPAID_ALLOWED_CHECKOUT_HOSTS
            or parsed.username is not None
            or parsed.password is not None
            or invalid_port
        ):
            raise ProviderProtocolError(provider_request_id=provider_request_id)

    def _normalize_checkout_status(
        self,
        response: ProviderHttpResponse,
        *,
        checkout_token: str,
        expectation: PaymentStatusExpectation,
    ) -> ProviderPaymentStatus:
        checkout = self._object(response.payload, "checkout", response.provider_request_id)
        if self._required_string(checkout, "token", response.provider_request_id) != checkout_token:
            raise ProviderValidationError(provider_request_id=response.provider_request_id)
        if str(checkout.get("shop_id")) != self._credentials.shop_id:
            raise ProviderValidationError(provider_request_id=response.provider_request_id)
        if checkout.get("transaction_type") != "authorization" or checkout.get("test") is not True:
            raise ProviderValidationError(provider_request_id=response.provider_request_id)
        order = self._object(checkout, "order", response.provider_request_id)
        self._validate_expected(order, expectation, response.provider_request_id)

        gateway_response = checkout.get("gateway_response")
        authorization = (
            gateway_response.get("authorization") if isinstance(gateway_response, dict) else None
        )
        transaction_id = (
            str(authorization.get("uid"))
            if isinstance(authorization, dict) and authorization.get("uid")
            else None
        )
        provider_status = checkout.get("status")
        if checkout.get("expired") is True:
            state = ProviderPaymentState.EXPIRED
        elif checkout.get("finished") is not True:
            state = ProviderPaymentState.CUSTOMER_ACTION_REQUIRED
        elif provider_status == "successful":
            if not isinstance(authorization, dict) or authorization.get("status") != "successful":
                raise ProviderProtocolError(provider_request_id=response.provider_request_id)
            self._validate_amount_currency(authorization, expectation, response.provider_request_id)
            state = ProviderPaymentState.AUTHORIZED
        elif provider_status in {"failed", "error"}:
            state = ProviderPaymentState.FAILED
        elif provider_status == "incomplete":
            state = ProviderPaymentState.CUSTOMER_ACTION_REQUIRED
        else:
            state = ProviderPaymentState.UNKNOWN
        return ProviderPaymentStatus(
            status=state,
            provider_payment_id=checkout_token,
            amount_minor=expectation.amount_minor,
            currency=expectation.currency,
            provider_request_id=response.provider_request_id,
            provider_transaction_id=transaction_id,
        )

    def _normalize_transaction_status(
        self,
        response: ProviderHttpResponse,
        *,
        checkout_token: str,
        expected_transaction_id: str,
        expectation: PaymentStatusExpectation,
    ) -> ProviderPaymentStatus:
        transaction = self._object(response.payload, "transaction", response.provider_request_id)
        if (
            self._required_string(transaction, "uid", response.provider_request_id)
            != expected_transaction_id
            or transaction.get("type") != "authorization"
            or transaction.get("test") is not True
        ):
            raise ProviderValidationError(provider_request_id=response.provider_request_id)
        self._validate_expected(transaction, expectation, response.provider_request_id)
        provider_status = transaction.get("status")
        if provider_status == "successful":
            state = ProviderPaymentState.AUTHORIZED
        elif provider_status == "failed":
            state = ProviderPaymentState.FAILED
        elif provider_status == "incomplete":
            state = ProviderPaymentState.PENDING
        else:
            state = ProviderPaymentState.UNKNOWN
        return ProviderPaymentStatus(
            status=state,
            provider_payment_id=checkout_token,
            amount_minor=expectation.amount_minor,
            currency=expectation.currency,
            provider_request_id=response.provider_request_id,
            provider_transaction_id=expected_transaction_id,
        )

    def _validate_expected(
        self,
        value: Mapping[str, Any],
        expectation: PaymentStatusExpectation,
        provider_request_id: str | None,
    ) -> None:
        if value.get("tracking_id") != expectation.payment_id:
            raise ProviderValidationError(provider_request_id=provider_request_id)
        self._validate_amount_currency(value, expectation, provider_request_id)

    @staticmethod
    def _validate_amount_currency(
        value: Mapping[str, Any],
        expectation: PaymentStatusExpectation,
        provider_request_id: str | None,
    ) -> None:
        if (
            value.get("amount") != expectation.amount_minor
            or value.get("currency") != expectation.currency
        ):
            raise ProviderValidationError(provider_request_id=provider_request_id)

    @staticmethod
    def _object(
        value: Mapping[str, Any], key: str, provider_request_id: str | None
    ) -> dict[str, Any]:
        item = value.get(key)
        if not isinstance(item, dict):
            raise ProviderProtocolError(provider_request_id=provider_request_id)
        return item

    @staticmethod
    def _required_string(
        value: Mapping[str, Any], key: str, provider_request_id: str | None
    ) -> str:
        item = value.get(key)
        if not isinstance(item, str) or not item:
            raise ProviderProtocolError(provider_request_id=provider_request_id)
        return item
