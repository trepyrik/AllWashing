from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.logging import REDACTED, redact_sensitive_data
from app.modules.payment_accounts.credentials import (
    BePaidCredentials,
    InMemoryPaymentCredentialResolver,
    PaymentProviderCredentials,
    get_payment_credential_resolver,
)
from app.modules.payment_accounts.errors import (
    PaymentAccountDisabled,
    PaymentAccountEnvironmentMismatch,
    PaymentAccountNotConfigured,
    PaymentAccountRoutingConflict,
    PaymentAccountSuspended,
    PaymentCredentialUnavailable,
)
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payment_accounts.resolver import (
    PaymentAccountResolver,
    validate_webhook_merchant_identity,
)
from app.modules.payment_accounts.schemas import (
    PaymentProviderAccountCreate,
    PaymentProviderAccountPatch,
)


def account(
    *,
    company_id: UUID,
    car_wash_id: UUID | None = None,
    mode: PaymentProviderAccountMode = PaymentProviderAccountMode.SANDBOX,
    status: PaymentProviderAccountStatus = PaymentProviderAccountStatus.ACTIVE,
    is_default: bool = False,
    merchant_id: str | None = None,
) -> PaymentProviderAccount:
    return PaymentProviderAccount(
        id=uuid4(),
        company_id=company_id,
        car_wash_id=car_wash_id,
        provider="fake",
        provider_mode=mode,
        external_merchant_id=merchant_id or f"merchant_{uuid4()}",
        credential_reference="fake/test",
        status=status,
        is_default=is_default,
    )


def test_car_wash_account_wins_over_company_default() -> None:
    company_id = uuid4()
    car_wash_id = uuid4()
    default = account(company_id=company_id, is_default=True)
    specific = account(company_id=company_id, car_wash_id=car_wash_id)

    resolved = PaymentAccountResolver.select_account(
        [default, specific],
        car_wash_id=car_wash_id,
        expected_mode=PaymentProviderAccountMode.SANDBOX,
    )

    assert resolved is specific


def test_company_default_is_used_without_wash_override() -> None:
    company_id = uuid4()
    default = account(company_id=company_id, is_default=True)

    resolved = PaymentAccountResolver.select_account(
        [default],
        car_wash_id=uuid4(),
        expected_mode=PaymentProviderAccountMode.SANDBOX,
    )

    assert resolved is default


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (PaymentProviderAccountStatus.SUSPENDED, PaymentAccountSuspended),
        (PaymentProviderAccountStatus.DISABLED, PaymentAccountDisabled),
    ],
)
def test_unavailable_account_status_cannot_be_resolved(
    status: PaymentProviderAccountStatus, error: type[Exception]
) -> None:
    configured = account(company_id=uuid4(), status=status, is_default=True)
    with pytest.raises(error):
        PaymentAccountResolver.select_account(
            [configured],
            car_wash_id=uuid4(),
            expected_mode=PaymentProviderAccountMode.SANDBOX,
        )


def test_missing_and_ambiguous_routes_fail_safely() -> None:
    car_wash_id = uuid4()
    with pytest.raises(PaymentAccountNotConfigured):
        PaymentAccountResolver.select_account(
            [],
            car_wash_id=car_wash_id,
            expected_mode=PaymentProviderAccountMode.SANDBOX,
        )
    conflicting = [
        account(company_id=uuid4(), car_wash_id=car_wash_id),
        account(company_id=uuid4(), car_wash_id=car_wash_id),
    ]
    with pytest.raises(PaymentAccountRoutingConflict):
        PaymentAccountResolver.select_account(
            conflicting,
            car_wash_id=car_wash_id,
            expected_mode=PaymentProviderAccountMode.SANDBOX,
        )


@pytest.mark.parametrize(
    ("account_mode", "runtime_mode"),
    [
        (PaymentProviderAccountMode.PRODUCTION, PaymentProviderAccountMode.SANDBOX),
        (PaymentProviderAccountMode.SANDBOX, PaymentProviderAccountMode.PRODUCTION),
    ],
)
def test_account_mode_mismatch_blocks_routing(
    account_mode: PaymentProviderAccountMode,
    runtime_mode: PaymentProviderAccountMode,
) -> None:
    configured = account(
        company_id=uuid4(),
        mode=account_mode,
        is_default=True,
    )
    with pytest.raises(PaymentAccountEnvironmentMismatch):
        PaymentAccountResolver.select_account(
            [configured],
            car_wash_id=uuid4(),
            expected_mode=runtime_mode,
        )


def test_webhook_merchant_identity_uses_bound_account() -> None:
    configured = account(company_id=uuid4(), merchant_id="expected_merchant")
    assert validate_webhook_merchant_identity(configured, "expected_merchant")
    assert not validate_webhook_merchant_identity(configured, "attacker_merchant")


@pytest.mark.asyncio
async def test_resolved_credentials_do_not_repr_serialize_log_or_leak_in_errors() -> None:
    api_key = "credential-value-that-must-not-leak"
    webhook_secret = "webhook-value-that-must-not-leak"
    credentials = PaymentProviderCredentials(
        api_key=SecretStr(api_key), webhook_secret=SecretStr(webhook_secret)
    )
    resolver = InMemoryPaymentCredentialResolver({"opaque/reference": credentials})

    resolved = await resolver.resolve("opaque/reference")
    output = resolved.model_dump_json() + repr(resolved) + repr(resolver)
    assert resolved.model_dump() == {}
    assert api_key not in output
    assert webhook_secret not in output
    redacted = redact_sensitive_data(
        {"credential_reference": "opaque/reference", "api_key": api_key}
    )
    assert redacted == {"credential_reference": REDACTED, "api_key": REDACTED}

    with pytest.raises(PaymentCredentialUnavailable) as exc_info:
        await resolver.resolve("missing/reference")
    assert "missing/reference" not in repr(exc_info.value)


@pytest.mark.asyncio
async def test_bepaid_environment_credentials_are_secret_safe_and_reference_scoped() -> None:
    secret = "bepaid-sandbox-secret-that-must-not-leak"
    settings = Settings(
        secret_key="application-secret-that-is-at-least-32-characters",  # gitleaks:allow
        env="test",
        payment_provider="bepaid",
        payment_provider_mode="sandbox",
        allow_fake_payment_provider=False,
        payment_return_base_url="https://app.example.test/payments/return",
        payment_webhook_base_url="https://api.example.test/payments/webhooks",
        bepaid_sandbox_credential_reference="bepaid/sandbox/merchant-one",
        bepaid_sandbox_shop_id="merchant-one",
        bepaid_sandbox_secret_key=secret,
        bepaid_sandbox_public_key="test-only-public-key",
    )
    resolver = get_payment_credential_resolver(settings)

    resolved = await resolver.resolve("bepaid/sandbox/merchant-one")

    assert isinstance(resolved, BePaidCredentials)
    assert resolved.shop_id == "merchant-one"
    assert resolved.model_dump() == {}
    assert secret not in resolved.model_dump_json()
    assert secret not in repr(resolved)
    with pytest.raises(PaymentCredentialUnavailable):
        await resolver.resolve("bepaid/sandbox/another-merchant")


def test_admin_schemas_reject_mass_assignment_and_credential_values() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        PaymentProviderAccountPatch.model_validate(
            {"credential_reference": "fake/test", "company_id": str(uuid4())}
        )
    with pytest.raises(ValidationError, match="opaque secret-store identifier"):
        PaymentProviderAccountCreate(
            company_id=uuid4(),
            provider="fake",
            provider_mode=PaymentProviderAccountMode.SANDBOX,
            external_merchant_id="merchant",
            credential_reference="sk-this-looks-like-a-secret",
        )
