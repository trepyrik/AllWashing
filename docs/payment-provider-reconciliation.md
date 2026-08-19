# Payment provider settlement reconciliation

Settlement reconciliation resolves a `CAPTURE` or `VOID` whose local outcome is unknown. The
classic failure is that bePaid commits the operation but its response is lost, or the worker
crashes after the response and before the database commit. Repeating a status query is safe;
guessing the outcome or submitting a replacement financial request is not.

> RECONCILIATION OBSERVES PROVIDER TRUTH. IT DOES NOT GUESS OR CREATE A NEW FINANCIAL OPERATION.

## Lookup and matching

The worker uses the immutable provider account stored on the authorization transaction. It does
not rerun merchant routing. If `provider_operation_id` is known, the worker queries that UID. If
it is absent, it queries the operation's unique, persisted tracking ID.

bePaid can return multiple recent transactions for one tracking ID. The worker evaluates the
complete result set and requires exactly one candidate matching all of:

- transaction type (`capture` or `void`);
- operation tracking ID;
- immutable parent authorization UID;
- integer minor-unit amount and trusted payment amount;
- exact currency;
- sandbox marker (`test == true`);
- immutable merchant/shop identity when the response exposes it.

Zero strict matches are treated as not found and remain unresolved. More than one strict match is
ambiguous and requires manual review. Result order is never used as evidence.

## Provider status semantics

- `successful` positively confirms the operation. The operation becomes `SUCCEEDED`; capture
  moves the payment to `PAID`, and void moves it to `CANCELLED`.
- `failed` is a definitive provider decline. The operation becomes `FAILED` and the payment moves
  to `MANUAL_REVIEW`. Equipment/session state is not rolled back.
- `incomplete` is not final. The operation remains unresolved and another GET is scheduled.
- unknown statuses and malformed or temporary responses never imply success.

A uniquely identified provider UID is stored once, including when the transaction is incomplete.
The binding is immutable; a different later UID is a security/manual-review conflict.

## Not found, retries, and leases

Not found does not mean that no provider side effect occurred. Provider indexing and response
timing can lag. Reconciliation uses independent database-backed attempt counters, exponential
bounded backoff, a maximum age, and a claim lease. `FOR UPDATE SKIP LOCKED` prevents normal
multi-worker duplication, while an expired lease lets another worker recover a crash. Database
locks are released before the external GET.

After the attempt or age horizon, the payment requires manual review. The worker never submits a
capture, void, refund, payment, or authorization, never invents a replacement RequestID, and does
not decide whether equipment delivered service.

## Manual-review repair

A provider-positive result may repair `MANUAL_REVIEW` only when `failure_code` proves that the
review was caused by an unresolved settlement outcome. This uses a dedicated reconciliation
transition; the generic payment state machine does not allow arbitrary `MANUAL_REVIEW -> PAID` or
`MANUAL_REVIEW -> CANCELLED` changes.

Webhook mismatches, merchant/security validation failures, corrupt bindings, and unknown
equipment execution remain under manual review. Unknown equipment creates no capture/void row and
is therefore outside this worker's scope.

## Privacy and operations

Provider responses can include card, token, customer, and address data. The adapter immediately
reduces them to a provider-neutral DTO containing only UID, type, status, tracking ID, parent UID,
amount, currency, test flag, and optional merchant identity. Raw responses are neither stored nor
logged. Audit events and structured logs contain only internal IDs and sanitized reconciliation
facts.

Run a bounded pass with:

```text
python -m scripts.process_payment_reconciliation --once
python -m scripts.process_payment_reconciliation --batch-size 100
```

Configuration:

- `BACKEND_PAYMENT_RECONCILIATION_BATCH_SIZE`
- `BACKEND_PAYMENT_RECONCILIATION_LEASE_SECONDS`
- `BACKEND_PAYMENT_RECONCILIATION_MAX_ATTEMPTS`
- `BACKEND_PAYMENT_RECONCILIATION_BASE_BACKOFF_SECONDS`
- `BACKEND_PAYMENT_RECONCILIATION_MAX_BACKOFF_SECONDS`
- `BACKEND_PAYMENT_RECONCILIATION_MAX_AGE_SECONDS`
