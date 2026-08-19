# Card top-up for an active wash session

Card session top-up adds credit to one concrete, physically active `WashSession`. It is not a
wallet, account balance, stored-value product, or saved-card charge. Every top-up has its own
`WashSessionTopUp`, `PaymentTransaction`, provider authorization, `ADD_CREDIT` command, and final
CAPTURE or VOID operation.

## Business and accounting invariants

- The authenticated customer must own the session.
- The session must be `STARTED`, `ACTIVE`, or `PAUSED`; its station must be `BUSY` and explicitly
  support `ADD_CREDIT`.
- The server derives the user, station, company, merchant account, provider, tariff, and currency.
- `PaymentTransaction.provider_account_id` is bound once and cannot be rerouted by a later default
  merchant change.
- Card data stays on the bePaid-hosted checkout page. AllWashing accepts no PAN, CVV/CVC, expiry,
  3DS OTP, billing, or card-token payload.
- Authorization permits an equipment attempt; it does not apply credit.
- Credit changes only after trusted `EXECUTED` or `ALREADY_EXECUTED` evidence.
- A top-up's credit is applied at most once and can be reconstructed from durable applied top-ups.
- CAPTURE and VOID are durable provider operations; neither is called from the equipment database
  transaction.
- An unknown equipment result creates no CAPTURE, no VOID, and no second `ADD_CREDIT`.
- The session accounting constraint remains:

```text
initial_credit_minor
+ top_up_credit_minor
- consumed_amount_minor
= remaining_credit_minor
```

## Allowed amounts

The backend is authoritative. The default BYN amounts are 500, 1000, 1500, and 2000 minor units
(5, 10, 15, and 20 BYN). Configure them with:

```dotenv
BACKEND_WASH_SESSION_TOP_UP_AMOUNTS_MINOR=500,1000,1500,2000
```

Values must be positive integer minor units. Flutter must read the options endpoint and must not
use a hard-coded list as its sole source of truth.

## API contract

All endpoints require the normal authenticated customer token.

### Read options

```http
GET /api/v1/wash-sessions/4c0f50cf-7512-4f27-b12f-aad512f71056/top-up-options
```

```json
{
  "currency": "BYN",
  "amounts_minor": [500, 1000, 1500, 2000]
}
```

### Create a top-up

```http
POST /api/v1/wash-sessions/4c0f50cf-7512-4f27-b12f-aad512f71056/top-ups
Authorization: Bearer <access-token>
Idempotency-Key: mobile-topup-018fe42b
Content-Type: application/json

{
  "amount_minor": 1000
}
```

```json
{
  "id": "9f8103f2-a88d-449b-9929-8c3c947a1d02",
  "payment_id": "fb1728a7-8859-4e97-a0ec-64dfbc510897",
  "status": "CUSTOMER_ACTION_REQUIRED",
  "amount_minor": 1000,
  "currency": "BYN",
  "checkout_url": "https://checkout.bepaid.by/...",
  "expires_at": "2026-08-19T10:10:00Z"
}
```

The request model forbids extra fields. In particular, the client cannot choose `user_id`,
`station_id`, `company_id`, `merchant_id`, `provider`, `provider_account_id`, currency, payment
status, callback URLs, equipment values, RequestID, or provider transaction identifiers.

`Idempotency-Key` uses the same strict ASCII contract as payment creation. The same session, key,
and amount returns the original logical top-up and checkout. Reusing the key with another amount
returns a conflict. A session row lock and a partial unique index enforce one unresolved top-up per
session. `MANUAL_REVIEW` is deliberately unresolved and blocks another top-up.

### Read status

```http
GET /api/v1/wash-sessions/4c0f50cf-7512-4f27-b12f-aad512f71056/top-ups/9f8103f2-a88d-449b-9929-8c3c947a1d02
```

The safe response contains only the top-up ID, payment ID, business status, amount, currency,
checkout URL, and checkout expiry. It never returns merchant routing, provider accounts,
credentials, RequestIDs, or provider UIDs.

The existing wash-session response already exposes `initial_credit_minor`,
`top_up_credit_minor`, `consumed_amount_minor`, `remaining_credit_minor`, and `currency` for the
active wash screen.

## Success sequence

```mermaid
sequenceDiagram
    participant App as Flutter app
    participant API as AllWashing API
    participant BP as bePaid hosted checkout
    participant WH as Trusted webhook
    participant EQ as Equipment worker/controller
    participant ST as Settlement worker

    App->>API: GET top-up-options
    App->>API: POST top-up + Idempotency-Key
    API->>API: lock/validate session and bind merchant
    API->>BP: create authorization checkout
    API-->>App: top_up_id + checkout_url
    App->>BP: open hosted card page
    BP-->>App: return/deep link (UX only)
    BP->>WH: Basic auth + signed raw webhook
    WH->>WH: verify account, signature, amount, currency, test, tracking, UID
    WH->>EQ: enqueue one ADD_CREDIT
    EQ->>EQ: stable equipment idempotency key
    EQ-->>API: EXECUTED or ALREADY_EXECUTED
    API->>API: apply session credit exactly once
    API->>ST: enqueue one CAPTURE
    ST->>BP: CAPTURE with stable RequestID
    BP-->>ST: successful
    ST->>API: Payment PAID; TopUp SETTLED
    App->>API: poll top-up status
    API-->>App: SETTLED
```

## Definitive equipment non-execution

If the session ends before dispatch, the command expires before dispatch, or the controller gives
positive `DEFINITIVELY_NOT_EXECUTED` evidence (including exhausted retryable non-execution), no
credit is added. Payment and top-up become `CANCEL_PENDING`, and exactly one VOID is enqueued.
Positive VOID evidence produces `CANCELLED`.

```mermaid
sequenceDiagram
    participant WH as Trusted webhook
    participant EQ as Equipment worker
    participant ST as Settlement worker
    participant BP as bePaid
    WH->>EQ: ADD_CREDIT
    EQ-->>EQ: DEFINITIVELY_NOT_EXECUTED
    EQ->>ST: enqueue one VOID
    Note over EQ,ST: session credit is unchanged
    ST->>BP: VOID authorization
    BP-->>ST: successful
    ST-->>WH: Payment and TopUp CANCELLED
```

## Unknown equipment result

`UNKNOWN_EXECUTION_STATE` means physical truth is unknown. The command is not retried, the session
moves to `RECONCILIATION_REQUIRED`, and payment/top-up move to `MANUAL_REVIEW`. The system creates
no CAPTURE or VOID because either choice could create financial harm. Operators must reconcile
controller evidence before taking a manual action.

## Capture failure and reconciliation

After credit is positively applied, the physical credit remains true regardless of later financial
outcomes:

- CAPTURE success: payment `PAID`, top-up `SETTLED`; credit is not incremented again.
- CAPTURE rejection: payment/top-up `MANUAL_REVIEW`; already-applied credit is retained.
- ambiguous/lost CAPTURE response: the same immutable operation and RequestID remain unresolved;
  provider reconciliation queries by UID or tracking ID without another `ADD_CREDIT`.
- reconciled success: payment `PAID`, top-up `SETTLED`; credit remains applied exactly once.
- reconciled failure or exhausted/mismatched evidence: `MANUAL_REVIEW`.

VOID uses the same durable unknown/reconciliation rules. A reconciled successful VOID changes the
top-up to `CANCELLED` and never changes session credit.

## Multiple and concurrent top-ups

Multiple sequential top-ups are supported after the previous top-up reaches `SETTLED`, `CANCELLED`,
or `FAILED`. Each has separate payment, provider authorization UID, `ADD_CREDIT`, CAPTURE/VOID,
tracking ID, and RequestID. The durable sum of applied top-ups explains `top_up_credit_minor`.

For the MVP, two unresolved top-ups cannot coexist on one session. Database row locking plus the
partial unique constraint enforce this across processes. Concurrent repeats of the same key return
one logical top-up; equipment and settlement workers also rely on database claims and unique
operation identities rather than Python locks.

## Mobile integration

1. On the active wash screen, call `top-up-options` and render 5/10/15/20 BYN (or the configured
   values).
2. Generate and persist a unique AllWashing `Idempotency-Key` for the user's tap.
3. POST the selected `amount_minor`.
4. Open `checkout_url` in the provider-hosted browser flow.
5. Treat the browser return/deep link only as navigation. It is not success evidence.
6. Poll the safe top-up status endpoint and refresh the active wash session.
7. Show “Credit added” only for `SETTLED`; show pending UI for intermediate states and support UI
   for `MANUAL_REVIEW`.

## Security and operations

The existing trusted bePaid endpoint remains the only bePaid webhook endpoint:

```text
POST /api/v1/payments/webhooks/bepaid
```

It retains bounded raw-body reading, duplicate auth-header rejection, HTTP Basic account
authentication, RSA/SHA-256 `Content-Signature`, exact immutable account binding, test-mode,
tracking ID, amount/currency, provider UID immutability, and inbox idempotency checks. Callback URLs
remain server-owned. Equipment receives session, station, amount, top-up, command timestamps, and a
stable idempotency key—never card or provider credentials.

Audit events use the `WASH_TOPUP_*` family and safe IDs/minor-unit metadata only. They contain no
card data or provider secrets.

This sandbox feature and its automated tests are not a production-readiness or PCI DSS compliance
claim. Production credentials, live provider penetration testing, disputes/chargebacks, saved
cards, wallets, and stored value remain outside scope.
