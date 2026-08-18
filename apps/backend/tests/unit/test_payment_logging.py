from app.core.logging import REDACTED, redact_sensitive_data
from app.integrations.payment_provider.sensitive_data import sanitize_payment_data_for_storage


def test_payment_log_redaction_is_recursive_and_preserves_business_ids() -> None:
    value = {
        "payment_id": "pay_123",
        "provider_payment_id": "provider_456",
        "card_number": "4111111111111111",
        "secret": "abc",
        "nested": {
            "cvv": "123",
            "items": [{"apiKey": "key"}, {"reservation_id": "res_123"}],
        },
    }

    redacted = redact_sensitive_data(value)

    assert redacted["payment_id"] == "pay_123"
    assert redacted["provider_payment_id"] == "provider_456"
    assert redacted["card_number"] == REDACTED
    assert redacted["secret"] == REDACTED
    assert redacted["nested"]["cvv"] == REDACTED
    assert redacted["nested"]["items"][0]["apiKey"] == REDACTED
    assert redacted["nested"]["items"][1]["reservation_id"] == "res_123"


def test_storage_policy_blocks_card_data_but_allows_provider_token_id() -> None:
    value = {
        "provider_token_id": "tok_123",
        "masked_pan": "**** **** **** 1234",
        "pan": "4111111111111111",
        "nested": {"otp": "999999"},
    }

    sanitized = sanitize_payment_data_for_storage(value)

    assert sanitized["provider_token_id"] == "tok_123"
    assert sanitized["masked_pan"] == "**** **** **** 1234"
    assert sanitized["pan"] == REDACTED
    assert sanitized["nested"]["otp"] == REDACTED
