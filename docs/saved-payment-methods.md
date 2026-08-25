# Saved payment methods

AllWashing's only acceptable saved-card design is provider tokenization. Flutter and Vue must never
collect or send PAN, CVV/CVC, PIN, magnetic-stripe data, or 3-D Secure OTPs. A frontend may refer only
to an internal `payment_method_id` and receives brand, last four digits, default flag, and status.

Migration `0014` adds `saved_payment_methods` with user ownership, provider/account routing, an
application-encrypted provider-token ciphertext, safe brand/last4 metadata, active/revoked status,
timestamps, and a PostgreSQL partial unique index enforcing one active default per user. Tokens use
a domain-separated Fernet key derived from the existing application secret and are never response
fields or log fields. Unlink is a soft revoke and revoked methods cannot be selected.

## Capability gate

The official beGateway-family documentation describes hosted checkout contracts for `oneclick` and
`recurring` tokenization and a later saved-card charge request. However, the current AllWashing
bePaid adapter implements only hosted authorization/capture/void/refund, does not request a card
contract, and does not parse token metadata. Repository documentation also previously excluded
saved cards. Merchant/acquirer enablement is unknown.

Consequently `GET /api/v1/payment-methods/capability` returns `SAVED_CARD_UNAVAILABLE`, and card-link
requests fail closed. `BACKEND_SAVED_CARDS_ENABLED` and `BACKEND_BEPAID_CARD_ON_FILE_ENABLED` remain
false placeholders and cannot override the missing verified adapter contract. Existing hosted
new-card checkout remains the supported fallback. No recurring subscription charge is enabled.

Provider work may proceed only after bePaid confirms the exact merchant/acquirer capability and
contract. The safe future flow is hosted card linking, signed callback/webhook token ingestion,
encrypted server-side storage, ownership checks, and provider-hosted customer action whenever
required.

Official platform references reviewed on 2026-08-25:

- <https://doc.begateway.com/en/integration/widget/payment_token/>
- <https://doc.begateway.com/en/dev_tools/tokenization/psp_tokenization/>
- <https://doc.begateway.com/en/reference/>
