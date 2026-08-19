from app.core.errors import DomainError


class ProviderError(Exception):
    """Safe provider-neutral failure; raw provider bodies must never be attached."""

    code = "provider_error"
    public_message = "Payment service is temporarily unavailable"
    ambiguous = False

    def __init__(self, *, provider_request_id: str | None = None) -> None:
        self.provider_request_id = provider_request_id
        super().__init__(self.public_message)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(provider_request_id={self.provider_request_id!r})"


class ProviderTimeoutError(ProviderError):
    code = "provider_timeout"
    ambiguous = True


class ProviderConnectionError(ProviderError):
    code = "provider_connection_error"
    ambiguous = True


class ProviderAuthenticationError(ProviderError):
    code = "provider_authentication_error"


class ProviderValidationError(ProviderError):
    code = "provider_validation_error"
    public_message = "Payment request could not be processed"


class ProviderRejectedError(ProviderError):
    code = "provider_rejected"
    public_message = "Payment was rejected"


class ProviderTemporaryError(ProviderError):
    code = "provider_temporary_error"
    ambiguous = True


class ProviderProtocolError(ProviderError):
    code = "provider_protocol_error"
    ambiguous = True


class ProviderNotFoundError(ProviderError):
    code = "provider_not_found"
    public_message = "Payment operation was not found"


class ProviderCapabilityError(ProviderError):
    code = "provider_capability_unavailable"
    public_message = "Payment operation is unavailable"


def to_safe_domain_error(error: ProviderError) -> DomainError:
    status_code = 402 if isinstance(error, ProviderRejectedError) else 503
    return DomainError(error.code, error.public_message, status_code=status_code)
