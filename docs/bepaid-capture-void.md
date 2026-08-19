# bePaid sandbox capture and void

This integration implements server-to-server full capture and full authorization void for the
bePaid sandbox. It does not enable production acquiring, refunds, partial operations, or a
customer-facing settlement endpoint.

The implementation follows the current official bePaid documentation for
[capture](https://docs.bepaid.by/en/integration/card_api/transactions/capture/),
[void](https://docs.bepaid.by/en/integration/card_api/transactions/void/),
[idempotent requests](https://docs.bepaid.by/en/using_api/idempotent_requests/), and
[API v3](https://docs.bepaid.by/en/using_api/api_v3/).

## Lifecycle and identifiers

```mermaid
flowchart TD
    A[Authorization] -->|equipment delivered| C[Capture]
    A -->|service not delivered| V[Void]
    C --> P[PAID]
    V --> X[CANCELLED]
```

The hosted checkout token identifies the customer checkout, while
`PaymentTransaction.provider_transaction_id` stores the immutable authorization UID. Capture and
void send that authorization UID as `parent_uid`. Their returned transaction UIDs are distinct and
are stored in `PaymentProviderOperation.provider_operation_id`; they never overwrite the
authorization UID.

Capture is allowed only from `CAPTURE_PENDING`, after the state machine has recorded confirmed
equipment start. Void is allowed only from `CANCEL_PENDING`, after a definitive non-fulfilment path
has been selected. Successful capture transitions through the state machine to `PAID`; successful
void transitions to `CANCELLED`. A successful capture and a void cannot coexist for one payment:
the payment row is locked during operation creation, state guards select one direction, and a
database-level unique financial-direction index provides a second boundary.

## Server-owned operation data

No public API accepts a parent UID, amount, account, merchant, endpoint, `tracking_id`, or
`RequestID`. The operation service reloads and locks the payment and its immutable
`provider_account_id`. The bound account must still be an active bePaid sandbox account for the
same company and merchant. Credentials are resolved from that account's credential reference and
remain outside PostgreSQL.

Only full operations are supported. Both capture and void use the trusted authorized card amount
in integer minor units. The domain service exposes no amount argument, so partial or
customer-selected amounts cannot reach the provider adapter.

## Durable idempotency and outcomes

`PaymentProviderOperation` persists a UUID `request_id`, operation type, bound account, amount,
currency, attempt count, safe provider status/code, and the returned operation UID. Its uniqueness
constraints cover `(payment_id, operation_type)` and `request_id`. The UUID is also deterministically
derived from the payment ID, operation type, and operation version, so a crash before or after row
creation cannot produce a different logical RequestID. Capture and void have different UUID inputs;
different payments cannot share a RequestID.

The adapter sends this value in bePaid's exact `RequestID` header. Every automatic HTTP retry and
later service retry reuses it. bePaid documents a 24-hour idempotency retention period, so delayed
reconciliation must not assume provider-side deduplication remains available indefinitely.

Provider outcomes remain distinct:

- `SUCCEEDED` records the provider operation UID and permits the domain state transition.
- `REJECTED` is a definitive provider result and moves either payment path to `MANUAL_REVIEW`;
  capture rejection is severe because service may already have been delivered.
- `UNKNOWN` records ambiguity and leaves `CAPTURE_PENDING` or `CANCEL_PENDING` unchanged.

In particular, `capture timeout != capture failure` and `void timeout != void failure`. A timeout,
disconnect, temporary provider response, malformed response, or other ambiguous protocol result is
stored as `UNKNOWN`. Capture ambiguity never triggers a compensating void, and neither ambiguous
operation marks the payment paid or cancelled.

## Validation, audit, and deferred orchestration

Successful responses must contain the expected transaction type, successful status,
authorization `parent_uid`, exact amount and currency, test-mode marker, tracking ID, and—when
present—the expected shop identity. Only safe neutral fields are retained. Raw responses, card,
customer, browser, authorization headers, secret keys, and credential references are neither
persisted nor logged.

Audit events record requested/succeeded/failed/unknown capture and void outcomes with safe IDs,
amount, status, and provider code. Structured logs use the same safe metadata.

Equipment execution currently stops at `CAPTURE_PENDING` after success or `CANCEL_PENDING` after a
definitive start failure. It does not call bePaid directly. A later task will add the durable
settlement outbox/worker that invokes these primitives and reconciles `UNKNOWN` operations.

Remaining risks include the absence of that reconciliation worker, no operation status lookup by a
new capture/void UID after a lost response, sandbox-only credential resolution, and no production
secret-manager integration. This foundation is not a claim of production readiness or PCI DSS
compliance.
