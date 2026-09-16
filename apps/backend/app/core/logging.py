import re
from collections.abc import Mapping
from typing import Any

import structlog
from structlog.types import EventDict, Processor, WrappedLogger

logger = structlog.get_logger()

REDACTED = "[REDACTED]"
SENSITIVE_LOG_KEY_CONCEPTS = frozenset(
    {
        "authorization",
        "api_key",
        "secret",
        "token",
        "password",
        "card_number",
        "pan",
        "cvv",
        "cvc",
        "pin",
        "otp",
        "credential",
        "signature",
        "webhook_key",
        "private_key",
        "public_key",
    }
)
BUSINESS_ID_KEYS = frozenset(
    {
        "payment_id",
        "provider_payment_id",
        "reservation_id",
        "wash_session_id",
        "station_id",
        "request_id",
        "provider_request_id",
        "provider_event_id",
        "webhook_event_id",
    }
)
SAFE_SECURITY_KEYS = frozenset({"signature_valid"})


def _normalize_key(key: object) -> str:
    value = re.sub(r"(?<!^)(?=[A-Z])", "_", str(key)).lower()
    return re.sub(r"[^a-z0-9]+", "_", value).strip("_")


def _is_sensitive_log_key(key: object) -> bool:
    normalized = _normalize_key(key)
    if normalized in BUSINESS_ID_KEYS or normalized in SAFE_SECURITY_KEYS:
        return False
    return any(concept in normalized for concept in SENSITIVE_LOG_KEY_CONCEPTS)


def redact_sensitive_data(value: Any) -> Any:
    """Return a recursively redacted copy suitable for structured logs."""
    if isinstance(value, Mapping):
        return {
            key: REDACTED if _is_sensitive_log_key(key) else redact_sensitive_data(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive_data(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_sensitive_data(item) for item in value)
    return value


def redact_sensitive_processor(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    return dict(redact_sensitive_data(event_dict))


def configure_logging() -> None:
    processors: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        redact_sensitive_processor,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.JSONRenderer(),
    ]
    structlog.configure(processors=processors, cache_logger_on_first_use=True)
