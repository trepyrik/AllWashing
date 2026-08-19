# Secure bePaid refund execution

AllWashing supports administrator-approved **full refunds only** through the bePaid sandbox. A refund request records intent; it is not evidence that money was returned.

> **REFUND REQUESTED != MONEY RETURNED.**
>
> **ONLY POSITIVE PROVIDER EVIDENCE MAY PRODUCE `REFUNDED`.**

## Flow

```text
PAID
  |
Refund approved
  |
REFUND_PENDING
  |
PaymentProviderOperation(REFUND)
  |
bePaid POST refund
  |-- success  -> REFUNDED
  |-- rejected -> MANUAL_REVIEW
  `-- unknown  -> reconciliation
                    |
              GET provider truth
                 |-- success    -> REFUNDED
                 `-- unresolved -> MANUAL_REVIEW
```

The administrative transaction locks the payment and refund, verifies the successful capture, creates or reuses exactly one durable `REFUND` provider operation, and commits. It never contacts bePaid. The existing settlement worker claims the operation with `FOR UPDATE SKIP LOCKED`, commits its lease before network I/O, calls the provider, and finalizes in a second transaction.

## Trusted financial binding

The refund amount and currency come from the immutable Task 7A refund record. The current product currency is `BYN`, and the amount must equal the captured amount because partial refunds are not supported. Immediately before submission, the worker verifies that committed refunds and active refund financial operations do not exceed the successful captured amount.

`parent_uid` comes only from this chain:

```text
Refund.capture_operation_id
  -> successful PaymentProviderOperation(CAPTURE)
  -> PaymentProviderOperation.provider_operation_id
```

An authorization UID, checkout token, payment tracking ID, merchant ID, or administrator input can never supply the refund parent. A missing or inconsistent successful capture UID blocks execution.

The merchant account is also immutable. Execution and reconciliation use `PaymentTransaction.provider_account_id`, require that account to remain active, and require `provider=bepaid` with `mode=SANDBOX`. Changing the company's current default account does not reroute a refund. Credentials are resolved from the bound account only and are never persisted in an operation, audit event, or log.

## Provider request

The provider call is:

```http
POST https://gateway.bepaid.by/transactions/refunds
Authorization: Basic <shop-id:secret-key>
X-API-Version: 3
RequestID: <durable-refund-request-id>
Content-Type: application/json
```

```json
{
  "request": {
    "parent_uid": "<successful-capture-uid>",
    "amount": 1250,
    "reason": "Service quality issue"
  }
}
```

The body follows the documented refund schema exactly. In particular, no `tracking_id` is added because the current refund documentation does not list it as a request field.

Administrator `reason_text` is never forwarded. Internal reason codes map deterministically to bounded, non-sensitive text:

| Internal code | Provider reason |
| --- | --- |
| `CUSTOMER_REQUEST` | `Customer request` |
| `SERVICE_NOT_DELIVERED` | `Service not delivered` |
| `SERVICE_QUALITY` | `Service quality issue` |
| `DUPLICATE_CHARGE` | `Duplicate charge` |
| `OPERATOR_CORRECTION` | `Operator correction` |
| `OTHER` | `Administrative refund` |

The shared hardened HTTP client provides TLS verification, explicit connect/read timeouts, bounded response reads, guarded JSON parsing, safe error mapping, and sanitized logging.

## Request identity and tracking

Each refund operation receives its own persisted UUIDv5 `RequestID`, derived from the immutable refund identity, operation type, and version. Retries and process restarts reuse that value and the same endpoint and payload. A capture, void, authorization, or different refund never shares it. After ambiguity, no replacement RequestID is generated.

The operation also has a unique persisted UUID tracking ID distinct from the capture tracking ID. It contains no PII and never changes. Because the current documented refund POST schema does not accept a tracking field, AllWashing retains it for correlation and for provider lookup when provider truth supplies that identity; it is not sent as an undocumented body field.

bePaid documents a 24-hour idempotency retention interval. The settlement worker may repeat the identical request only inside the configured safety window. Outside it, POST retries stop and GET-only reconciliation takes over.

## Response validation and outcomes

A direct success is accepted only when the returned transaction proves all supplied invariants:

- `type == refund`
- `status == successful`
- `parent_uid` equals the successful capture UID
- `amount` equals the trusted refund amount in integer minor units
- `currency == BYN`
- `test == true`
- shop identity matches the bound account when supplied
- the new refund transaction UID is present

The refund UID is stored on the refund operation and refund record. It never overwrites the distinct authorization or capture UID.

A fully validated success moves the operation and refund to `SUCCEEDED` and the payment to `REFUNDED`. A definitive provider rejection moves the operation and refund to `FAILED` and the payment to `MANUAL_REVIEW`; it never claims that funds were returned. A timeout, connection loss after submission, malformed response, or invariant mismatch produces `UNKNOWN`. The payment remains `REFUND_PENDING`, and the operation is retried safely or reconciled without creating a new logical refund.

## Reconciliation

The existing payment reconciliation worker handles unresolved refund operations and performs GET requests only. A known provider refund UID is queried directly. Without a UID, the worker uses the operation's unique tracking ID where provider results expose it.

Every returned transaction is inspected. A candidate must match refund type, operation tracking ID, capture parent UID, amount, currency, sandbox flag, merchant identity when supplied, and a known UID when one exists. Exactly one strict match may reconcile. Zero matches remain unresolved; multiple strict matches or any identity conflict require manual review. The code never selects `results[0]` as financial truth.

A proven successful candidate persists the refund UID idempotently and moves the refund and payment to `SUCCEEDED` and `REFUNDED`. A proven failed candidate leads to manual review. An incomplete result or not-found response remains unresolved and receives bounded reconciliation retries. Exhausting the configured time/attempt horizon leads to `MANUAL_REVIEW`; absence is never treated as proof that no refund occurred.

## Cancellation and refund versus void

A refund may be cancelled locally only while its provider operation is unclaimed, `PENDING`, and has never started an attempt. Cancellation marks both the refund and provider operation cancelled and restores the payment to `PAID`. Once a worker claims the operation—or the provider might have observed it—administrative cancellation is rejected. An `UNKNOWN` result must be reconciled.

A void reverses an uncaptured authorization. A refund returns money after a successful capture. The CAPTURE/VOID exclusivity constraint intentionally does not include REFUND, so `AUTHORIZATION -> CAPTURE -> REFUND` is valid, while a successfully voided payment cannot be refunded.

## Audit and operations

Provider enqueue, request, success, failure, unknown, reconciliation success/failure, and reconciliation exhaustion emit safe audit events. Metadata is limited to identifiers, immutable financial binding, attempts, and result codes. Raw provider responses, Authorization headers, credentials, credential references, card data, and administrator free-form reason text are excluded. The existing commands process refund work:

```bash
python -m scripts.process_payment_settlement_outbox --once
python -m scripts.process_payment_reconciliation --once
```

## Known limitations

- Full refunds only; no partial or multiple-refund execution.
- Sandbox bePaid accounts only; production execution is disabled.
- Administrator workflow only; no customer- or owner-triggered execution.
- No refund webhook ingestion.
- No chargebacks, disputes, saved cards, wallets, Apple Pay, Google Pay, or provider failover.
- Tracking fallback depends on provider status-query results containing the refund operation tracking ID. The documented refund POST does not accept that field, so zero-match lookups remain safely unresolved and eventually require manual review.

Provider semantics are based on bePaid's current documentation for [refund transactions](https://docs.bepaid.by/en/integration/card_api/transactions/refund/), [idempotent requests](https://docs.bepaid.by/en/using_api/idempotent_requests/), [status queries](https://docs.bepaid.by/en/integration/card_api/transactions/status_query/), [transaction statuses](https://docs.bepaid.by/en/integration/card_api/statuses/), [Shop ID and Secret Key authentication](https://docs.bepaid.by/en/using_api/id_key/), [API v3](https://docs.bepaid.by/en/using_api/api_v3/), and [error responses](https://docs.bepaid.by/en/integration/card_api/error_response/).
