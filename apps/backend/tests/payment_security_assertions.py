from collections.abc import Iterable

from app.modules.payments.models import (
    PaymentProviderOperation,
    PaymentProviderOperationStatus,
    PaymentProviderOperationType,
    PaymentStatus,
    PaymentTransaction,
)


def assert_money_conservation(
    *,
    authorized_amount_minor: int,
    captured_amount_minor: int,
    refunded_amount_minor: int,
) -> None:
    """Assert the full-refund MVP's side-effect-free minor-unit invariant."""
    for value in (authorized_amount_minor, captured_amount_minor, refunded_amount_minor):
        assert type(value) is int, "financial amounts must use integer minor units"
        assert value >= 0, "financial amounts must be non-negative"
    assert captured_amount_minor <= authorized_amount_minor
    assert refunded_amount_minor <= captured_amount_minor
    assert refunded_amount_minor in {0, captured_amount_minor}


def assert_irreversible_state_has_provider_evidence(
    payment: PaymentTransaction,
    operations: Iterable[PaymentProviderOperation],
) -> None:
    """Reject irreversible local states that lack their provider transaction evidence."""
    succeeded = {
        operation.operation_type: operation
        for operation in operations
        if operation.status == PaymentProviderOperationStatus.SUCCEEDED
        and operation.provider_operation_id
    }
    if payment.status == PaymentStatus.PAID:
        assert PaymentProviderOperationType.CAPTURE in succeeded
    elif payment.status == PaymentStatus.CANCELLED:
        assert PaymentProviderOperationType.VOID in succeeded
    elif payment.status == PaymentStatus.REFUNDED:
        refund = succeeded.get(PaymentProviderOperationType.REFUND)
        capture = succeeded.get(PaymentProviderOperationType.CAPTURE)
        assert refund is not None and capture is not None
        assert refund.parent_provider_transaction_id == capture.provider_operation_id
