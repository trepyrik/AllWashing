from collections.abc import Mapping
from typing import Any

REDACTED = "[REDACTED]"

# AllWashing intentionally never persists these payment data classes. Provider-hosted
# payment UI is responsible for collecting cardholder authentication and card data.
PROHIBITED_STORAGE_CONCEPTS = frozenset(
    {
        "authorization",
        "api_key",
        "card_number",
        "credential",
        "cvc",
        "cvv",
        "magnetic_stripe",
        "otp",
        "pan",
        "password",
        "pin",
        "secret",
        "signature",
        "track_data",
    }
)

ALLOWED_PAYMENT_METADATA = frozenset(
    {
        "provider_payment_id",
        "provider_token_id",
        "masked_pan",
        "card_brand",
        "expiration_month",
        "expiration_year",
        "provider_status",
        "payment_timestamp",
    }
)


def sanitize_payment_data_for_storage(value: Any) -> Any:
    """Recursively remove prohibited payment values before durable persistence."""
    if isinstance(value, Mapping):
        sanitized: dict[Any, Any] = {}
        for key, item in value.items():
            normalized = str(key).strip().lower().replace("-", "_")
            if normalized in ALLOWED_PAYMENT_METADATA:
                sanitized[key] = sanitize_payment_data_for_storage(item)
            elif any(concept in normalized for concept in PROHIBITED_STORAGE_CONCEPTS):
                sanitized[key] = REDACTED
            else:
                sanitized[key] = sanitize_payment_data_for_storage(item)
        return sanitized
    if isinstance(value, list):
        return [sanitize_payment_data_for_storage(item) for item in value]
    if isinstance(value, tuple):
        return tuple(sanitize_payment_data_for_storage(item) for item in value)
    return value
