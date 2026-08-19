# Secure payment refund domain

Task 7A implements the approval and persistence boundary for full card refunds. It deliberately
does not execute a provider refund. Provider execution, durable refund operations, and refund
reconciliation belong to Task 7B.

## Refund versus void

- **VOID** applies when an authorization was not captured, normally because equipment
  definitively did not start. It releases/cancels the authorization.
- **REFUND** applies only after funds were captured and the payment is proven `PAID`. It creates a
  new financial transaction whose parent is the successful capture transaction.

Refund is never used to guess around an unresolved capture or unknown equipment outcome.

## Full-refund-only rule

The MVP supports one full refund for the complete refundable capture amount. The client cannot
submit an amount, currency, provider, account, merchant, parent UID, capture UID, RequestID, or
provider endpoint. The server derives all financial facts from trusted records.

The refundable calculation is structured as:

```text
successful captured minor units - successful/in-flight refunded minor units
```

The result must be positive and, for Task 7A, must equal the complete capture amount. Amounts are
integers in minor currency units. Partial and multiple partial refunds are deferred, although the
refund ledger can later sum multiple terminal/in-flight records without changing its core model.

## Eligibility and immutable binding

Creation requires all of the following:

- an existing payment in `PAID`;
- the immutable, active provider account used for authorization and capture;
- matching company, provider, and merchant identity;
- exactly the payment's deterministic `CAPTURE` operation;
- a `SUCCEEDED` capture with an immutable provider operation UID;
- matching authorization parent UID, account, tracking ID, positive amount, and currency;
- no active refund and no captured amount already committed to another refund.

The refund stores internal references to both the payment and successful capture. Its payment,
capture, provider-account, amount, and currency bindings are immutable. Changing the company's
default provider account does not reroute the refund.

The future bePaid refund `parent_uid` must be the capture's provider operation UID, not the
authorization UID, checkout token, tracking ID, or merchant ID.

## Authorization and lifecycle

Only `PLATFORM_ADMIN` and `SUPER_ADMIN` may create or cancel a financial refund workflow. Customer,
owner, manager, and support roles have no refund-execution endpoint.

An accepted administrative request is approved atomically and transitions:

```text
Payment: PAID -> REFUND_PENDING
Refund:  APPROVED
```

Task 7A never sets `REFUNDED`. Only a positive provider result in Task 7B may do so. An `APPROVED`
refund may be cancelled before provider execution, returning the payment to `PAID` through a
dedicated guarded transition. `PROVIDER_PENDING`, `UNKNOWN`, `SUCCEEDED`, and manual-review records
cannot be cancelled or deleted through this workflow.

## Concurrency and idempotency

Creation locks the payment row before checking eligibility, capture binding, and committed refund
amount. A partial unique database index allows at most one active refund workflow per payment.
Together these protections prevent concurrent administrators or processes from over-refunding.

`Idempotency-Key` and a SHA-256 hash of the normalized payment/reason payload identify an
administrative request. Repeating the same key and payload returns the same refund. Reusing the key
with another payment or payload returns a conflict.

## Reasons, privacy, and audit

Every refund uses a constrained reason code. Optional reason text is trimmed, whitespace-normalized,
control-character-free, rejects recognizable card credentials, and is bounded to 255 characters.
It is not sent to a provider in Task 7A and is excluded from logs and audit metadata.

Creation records `payment_refund_requested` and `payment_refund_approved`; pre-provider cancellation
records `payment_refund_cancelled`. Audit metadata contains only internal IDs, company, integer
amount, currency, reason code, actor, and request correlation ID. Admin API responses omit capture
UIDs, provider-account details, merchant identity, RequestID/idempotency internals, credentials,
and provider payloads.

## Administrative API

```text
POST /api/v1/admin/payments/{payment_id}/refunds
GET  /api/v1/admin/payments/{payment_id}/refunds
GET  /api/v1/admin/refunds/{refund_id}
POST /api/v1/admin/refunds/{refund_id}/cancel
```

Creation accepts only:

```json
{
  "reason_code": "CUSTOMER_REQUEST",
  "reason_text": "Optional administrative context"
}
```

No endpoint hard-deletes a refund record. Task 7B will add provider execution using a new refund
transaction and the durable operation/reconciliation architecture.
