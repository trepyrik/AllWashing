from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.errors import ConflictError
from app.modules.payments.invariants import validate_capture_amount, validate_refund_amount
from app.modules.payments.models import (
    PaymentProviderOperationType,
    PaymentStatus,
    PaymentTransaction,
)
from app.modules.payments.provider_operations import provider_operation_request_id
from app.modules.payments.schemas import PaymentCreate
from app.modules.payments.state_machine import PaymentStateMachine


def payment(status: PaymentStatus) -> PaymentTransaction:
    return PaymentTransaction(
        id=uuid4(),
        user_id=uuid4(),
        company_id=uuid4(),
        car_wash_id=uuid4(),
        station_id=uuid4(),
        reservation_id=uuid4(),
        tariff_version_id=uuid4(),
        provider="fake",
        amount_minor=1000,
        bonus_amount_minor=0,
        card_amount_minor=1000,
        currency="BYN",
        status=status,
        idempotency_key="idem-key",
        request_hash="hash",
        payment_method="fake",
    )


def test_capture_cannot_exceed_authorized_amount() -> None:
    validate_capture_amount(authorized_amount_minor=1000, capture_amount_minor=1000)
    with pytest.raises(ConflictError, match="authorized amount"):
        validate_capture_amount(authorized_amount_minor=1000, capture_amount_minor=1001)


def test_provider_operation_request_ids_are_stable_and_disjoint() -> None:
    first_payment = uuid4()
    second_payment = uuid4()
    capture = provider_operation_request_id(first_payment, PaymentProviderOperationType.CAPTURE)
    assert capture == provider_operation_request_id(
        first_payment, PaymentProviderOperationType.CAPTURE
    )
    assert capture != provider_operation_request_id(
        first_payment, PaymentProviderOperationType.VOID
    )
    assert capture != provider_operation_request_id(
        second_payment, PaymentProviderOperationType.CAPTURE
    )


def test_refund_cannot_exceed_captured_refundable_amount() -> None:
    validate_refund_amount(
        captured_amount_minor=1000,
        already_refunded_minor=400,
        refund_amount_minor=600,
    )
    with pytest.raises(ConflictError, match="captured refundable amount"):
        validate_refund_amount(
            captured_amount_minor=1000,
            already_refunded_minor=400,
            refund_amount_minor=601,
        )


def test_redirect_success_cannot_mark_payment_paid() -> None:
    item = payment(PaymentStatus.AUTHORIZATION_PENDING)
    with pytest.raises(ConflictError):
        PaymentStateMachine.transition(
            item,
            expected_status=PaymentStatus.AUTHORIZATION_PENDING,
            new_status=PaymentStatus.PAID,
        )


@pytest.mark.parametrize(
    "field",
    [
        "status",
        "provider_account_id",
        "provider",
        "company_id",
        "external_merchant_id",
        "return_url",
        "notification_url",
    ],
)
def test_mobile_cannot_submit_server_owned_payment_fields(field: str) -> None:
    payload = {
        "reservation_id": "c48a847f-16d8-4cc5-8500-a3b956573ac0",
        "amount_minor": 1000,
        "payment_method": "card",
        field: "attacker-controlled",
    }
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        PaymentCreate.model_validate(payload)
