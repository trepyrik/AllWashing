from app.core.errors import ConflictError


def validate_capture_amount(*, authorized_amount_minor: int, capture_amount_minor: int) -> None:
    if capture_amount_minor <= 0:
        raise ConflictError("invalid_capture_amount", "Capture amount must be positive")
    if capture_amount_minor > authorized_amount_minor:
        raise ConflictError(
            "capture_exceeds_authorization",
            "Capture amount exceeds the authorized amount",
        )


def validate_refund_amount(
    *, captured_amount_minor: int, already_refunded_minor: int, refund_amount_minor: int
) -> None:
    refundable_amount = captured_amount_minor - already_refunded_minor
    if refund_amount_minor <= 0:
        raise ConflictError("invalid_refund_amount", "Refund amount must be positive")
    if refund_amount_minor > refundable_amount:
        raise ConflictError(
            "refund_exceeds_captured_amount",
            "Refund amount exceeds the captured refundable amount",
        )
