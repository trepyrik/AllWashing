from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.errors import ConflictError
from app.modules.payments.models import PaymentStatus, PaymentTransaction
from app.modules.payments.schemas import PaymentCreate
from app.modules.payments.service import payload_hash, validate_allowed_amount
from app.modules.payments.state_machine import PaymentStateMachine


def payment(status: PaymentStatus = PaymentStatus.CREATED) -> PaymentTransaction:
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


def test_successful_payment_state_path() -> None:
    item = payment()
    path = [
        PaymentStatus.CHECKOUT_PENDING,
        PaymentStatus.AUTHORIZATION_PENDING,
        PaymentStatus.AUTHORIZED,
        PaymentStatus.EQUIPMENT_START_PENDING,
        PaymentStatus.EQUIPMENT_STARTED,
        PaymentStatus.CAPTURE_PENDING,
        PaymentStatus.PAID,
    ]
    for next_status in path:
        PaymentStateMachine.transition(item, expected_status=item.status, new_status=next_status)
    assert item.status == PaymentStatus.PAID


def test_invalid_transition_is_rejected() -> None:
    item = payment()
    with pytest.raises(ConflictError):
        PaymentStateMachine.transition(
            item, expected_status=PaymentStatus.CREATED, new_status=PaymentStatus.PAID
        )


def test_refund_state_path() -> None:
    item = payment(PaymentStatus.PAID)
    PaymentStateMachine.transition(
        item,
        expected_status=PaymentStatus.PAID,
        new_status=PaymentStatus.REFUND_PENDING,
    )
    PaymentStateMachine.transition(
        item,
        expected_status=PaymentStatus.REFUND_PENDING,
        new_status=PaymentStatus.REFUNDED,
    )
    assert item.status == PaymentStatus.REFUNDED


def test_payload_hash_is_deterministic_and_payload_sensitive() -> None:
    payload = PaymentCreate(reservation_id=uuid4(), amount_minor=1000, payment_method="fake")
    assert payload_hash(payload) == payload_hash(payload)
    changed = payload.model_copy(update={"amount_minor": 1500})
    assert payload_hash(payload) != payload_hash(changed)


def test_allowed_amount_validation() -> None:
    validate_allowed_amount(1000)
    with pytest.raises(ConflictError):
        validate_allowed_amount(999)


def test_production_rejects_fake_provider() -> None:
    with pytest.raises(ValueError, match="forbidden in production"):
        Settings(
            secret_key="x" * 32,
            env="production",
            payment_provider="fake",
            allow_fake_payment_provider=True,
        )
