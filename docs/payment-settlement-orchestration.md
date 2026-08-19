# Payment settlement orchestration

This layer connects physical equipment truth to financial settlement without treating the
controller, PostgreSQL, and bePaid as one atomic system. The equipment worker never calls bePaid.
It records the normalized controller outcome, changes the payment state, and creates one durable
`PaymentProviderOperation` in the same database transaction. A separate settlement worker owns
provider communication.

## Decision flow

```text
Trusted Authorization
    |
START_SESSION
    |
    +-- EXECUTED ----------> CAPTURE_PENDING
    |                            |
    |                         CAPTURE
    |                            |
    |                           PAID
    |
    +-- DEFINITIVE NO -----> CANCEL_PENDING
    |                            |
    |                           VOID
    |                            |
    |                        CANCELLED
    |
    +-- UNKNOWN -----------> MANUAL_REVIEW
                                 |
                          no financial guess
```

`EXECUTED` and `ALREADY_EXECUTED` are trusted evidence that service was delivered, so they may
enqueue CAPTURE. `DEFINITIVELY_NOT_EXECUTED` is positive evidence that service was not delivered,
so it may enqueue VOID. `RETRYABLE_NOT_EXECUTED` retains the same command and idempotency key until
the bounded equipment policy produces a terminal result. `UNKNOWN_EXECUTION_STATE` means the
command may have executed; it moves the payment to `MANUAL_REVIEW`, the session to
`RECONCILIATION_REQUIRED`, and enqueues no financial operation.

UNKNOWN is not FAILED.

NO DEFINITIVE EQUIPMENT RESULT = NO AUTOMATIC CAPTURE OR VOID.

## Transaction boundaries

```mermaid
sequenceDiagram
    participant E as Equipment worker
    participant DB as PostgreSQL
    participant C as Wash controller
    participant S as Settlement worker
    participant P as Payment provider

    E->>DB: claim START_SESSION, mark DISPATCHED
    DB-->>E: commit
    E->>C: execute with stable equipment idempotency key
    C-->>E: normalized execution outcome
    E->>DB: lock command/session/payment; persist outcome;
    E->>DB: transition intent + enqueue provider operation
    DB-->>E: commit
    S->>DB: SKIP LOCKED claim; PROCESSING + lease + attempt
    DB-->>S: commit
    S->>P: CAPTURE or VOID with immutable payload
    P-->>S: provider result
    S->>DB: verify claim token; finalize operation/payment
    DB-->>S: commit
```

No database transaction or row lock is held during either external call. A stale dispatched
equipment command is treated as unknown rather than blindly sent again. A settlement operation
uses `FOR UPDATE SKIP LOCKED`, a unique claim token, and `lease_expires_at`, allowing multiple
workers while preventing normal double execution.

## Durable provider operation

`PaymentProviderOperation` is the financial outbox. Its immutable request identity contains the
operation type, payment, original provider account, parent authorization UID, amount, currency,
provider tracking ID, and RequestID. The tracking ID is the persisted provider-operation UUID and
does not contain customer data. Database constraints allow only one financial direction per
payment, preventing CAPTURE and VOID from coexisting.

The worker resolves the adapter from the payment's original immutable provider account. It does
not rerun merchant routing or use a newly selected company default.

## Crash and retry behavior

Before HTTP, the worker commits `PROCESSING`, a claim token, the attempt timestamp, and a lease.
If it crashes before sending, lease expiry makes the same operation eligible again. If the provider
succeeds but the worker crashes before finalization, the database still has an unresolved leased
operation. Recovery sends the same endpoint, RequestID, tracking ID, parent UID, amount, and
currency; it never invents a second logical request.

bePaid documents that an idempotent request uses a UUID `RequestID`, must repeat the same request
against the same endpoint, and is retained for 24 hours. This service uses a configurable safety
window of 23 hours by default. Within that window, ambiguous results use bounded exponential
backoff with deterministic jitter and the same RequestID. At the maximum attempt count or outside
the safety window, the operation remains `UNKNOWN`, automatic sending stops, and the payment moves
to `MANUAL_REVIEW`. A new RequestID is never generated for an unresolved operation.

References:

- [bePaid idempotent requests](https://docs.bepaid.by/en/using_api/idempotent_requests/)
- [bePaid transaction status query](https://docs.bepaid.by/en/integration/card_api/transactions/status_query/)

## Finalization and remaining gap

A positive CAPTURE result moves `CAPTURE_PENDING` to `PAID`; a positive VOID result moves
`CANCEL_PENDING` to `CANCELLED`. A definitive rejection moves the operation to `FAILED` and the
payment to `MANUAL_REVIEW`. An ambiguous provider result remains `UNKNOWN` and never triggers the
opposite financial action. A capture failure does not roll back a physically started wash session.

Full provider reconciliation is intentionally deferred. The persisted parent UID, provider
tracking ID, RequestID, provider operation UID/status, and unknown timestamp are the inputs for a
future read-only reconciliation workflow. This implementation is sandbox/development
infrastructure and does not claim production readiness or PCI DSS compliance.
