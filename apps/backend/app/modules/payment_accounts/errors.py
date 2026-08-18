from app.core.errors import ConflictError, DomainError


class PaymentAccountNotConfigured(ConflictError):
    def __init__(self) -> None:
        super().__init__("payment_account_not_configured", "Payment account is unavailable")


class PaymentAccountSuspended(ConflictError):
    def __init__(self) -> None:
        super().__init__("payment_account_suspended", "Payment account is unavailable")


class PaymentAccountDisabled(ConflictError):
    def __init__(self) -> None:
        super().__init__("payment_account_disabled", "Payment account is unavailable")


class PaymentAccountRoutingConflict(ConflictError):
    def __init__(self) -> None:
        super().__init__("payment_account_routing_conflict", "Payment account is unavailable")


class PaymentAccountEnvironmentMismatch(ConflictError):
    def __init__(self) -> None:
        super().__init__("payment_account_environment_mismatch", "Payment account is unavailable")


class PaymentCredentialUnavailable(DomainError):
    def __init__(self) -> None:
        super().__init__(
            "payment_credentials_unavailable",
            "Payment account is unavailable",
            status_code=503,
        )
