# Sprint 3: payment and station-start flow

This increment is a safe fake-provider foundation, not a production acquiring or wash-controller
integration. PostgreSQL is the source of truth; Redis does not store critical state.

## Architecture and data model

The FastAPI backend remains a modular monolith. New code follows
`router -> service -> repository -> database`; provider adapters live under `app/integrations`.
Only `PaymentStateMachine` changes payment status. Webhooks synchronously persist and validate
events before transitions. Equipment delivery uses a transactional PostgreSQL outbox runnable
directly, through a CLI, or later through Celery.

- `station_reservations`: user, station, fixed published tariff, lifecycle, and expiry.
- `payment_transactions`: integer minor-unit amounts, provider references, request hash,
  per-user idempotency key, explicit state, and safe failure fields.
- `payment_events`: raw signed webhook inbox, unique by provider and provider event ID.
- `refunds`: full-refund attempts; partial refund orchestration is deferred.
- `wash_sessions`: fixed tariff and credit fields with database-enforced
  `initial + top_up - consumed = remaining`.
- `equipment_commands`: outbox command, unique idempotency key, expiry, attempts, and result times.
- `audit_logs`: critical domain actions without card data or secrets.

Money is always integer minor units: `1000` means `10.00 BYN`.

## Lifecycles and invariants

Reservations follow `ACTIVE -> CONSUMED | CANCELLED | EXPIRED`. Creation locks the station row
with `FOR UPDATE`, expires stale rows in the transaction, and has a partial unique index for one
`ACTIVE` reservation per station. Correctness does not depend on cleanup.

Successful payments follow:

`CREATED -> CHECKOUT_PENDING -> AUTHORIZATION_PENDING -> AUTHORIZED ->`
`EQUIPMENT_START_PENDING -> EQUIPMENT_STARTED -> CAPTURE_PENDING -> PAID`.

Authorization failure ends in `FAILED`. Pre-execution equipment failure follows
`AUTHORIZED -> EQUIPMENT_START_PENDING -> CANCEL_PENDING -> CANCELLED`. Full refund follows
`PAID -> REFUND_PENDING -> REFUNDED`. Provider mismatches, impossible state, void failure, and
capture failure after equipment execution enter `MANUAL_REVIEW`.

Payment creation requires `Idempotency-Key`. Same key plus the same canonical payload returns the
existing payment; changed payload returns HTTP 409. Reservation consumption, bonus deduction, and
payment creation are transactional. No PAN, CVV, or raw card fields are accepted or stored.

## Successful payment and equipment start

```mermaid
sequenceDiagram
    participant App
    participant API
    participant DB as PostgreSQL
    participant Pay as Fake payment
    participant Worker
    participant Eq as Fake equipment
    App->>API: Reserve station
    API->>DB: Lock station + create ACTIVE reservation
    App->>API: Create payment + Idempotency-Key
    API->>DB: Create payment + consume reservation
    Pay->>API: Signed authorization webhook
    API->>DB: Inbox + session + START command (one transaction)
    Worker->>DB: SELECT FOR UPDATE SKIP LOCKED
    Worker->>Eq: START_SESSION(idempotency_key)
    Eq-->>Worker: EXECUTED / ALREADY_EXECUTED
    Worker->>Pay: Capture authorization
    Worker->>DB: PAID + session STARTED + station BUSY
```

## Equipment failure and authorization cancellation

```mermaid
sequenceDiagram
    participant Worker
    participant DB as PostgreSQL
    participant Eq as Equipment
    participant Pay as Payment provider
    Worker->>DB: Lock pending command
    Worker->>Eq: Execute START_SESSION
    Eq-->>Worker: station_busy / terminal error
    Worker->>DB: Command FAILED + session START_FAILED + CANCEL_PENDING
    Worker->>Pay: Void authorization
    Pay-->>Worker: success
    Worker->>DB: Payment CANCELLED + audit
```

## Duplicate webhook handling

```mermaid
flowchart TD
    A[Receive raw webhook] --> B{Provider event already stored?}
    B -- Yes --> C[Return accepted duplicate=true]
    B -- No --> D[Persist inbox row]
    D --> E[Verify signature and match payment]
    E --> F{Amount currency account and state valid?}
    F -- No --> G[Reject event and MANUAL_REVIEW]
    F -- Yes --> H[Apply one explicit transition]
    H --> I[Commit and return accepted]
```

## Transactional outbox

```mermaid
flowchart LR
    W[Authorization webhook transaction] --> S[Create one WashSession]
    S --> O[Create one START_SESSION command]
    O --> C[Commit]
    C --> P[Worker polls with SKIP LOCKED]
    P --> E[Idempotent equipment adapter]
    E --> R[Persist result and payment transition]
```

## Webhooks, sessions, and outbox processing

`POST /api/v1/payments/webhooks/fake` saves raw JSON, verifies HMAC through the adapter, matches
provider payment ID, and validates amount, currency, optional provider account, and local state.
Duplicates never repeat business effects. A mobile deep link is never proof of payment.

Authorization creates one session and one start command in the same transaction. Session status is
`START_PENDING`, then `STARTED` on execution or `START_FAILED` on terminal pre-execution failure.
The fixed tariff and credit fields remain compatible with `BillingAccumulator`; real telemetry
billing, top-ups, pause/stop, and completion are deferred until a controller contract exists.

Run available commands:

```powershell
docker compose exec backend python -m scripts.process_equipment_outbox
```

The processor locks rows with `FOR UPDATE SKIP LOCKED`, increments attempts, rejects expiry,
retries only retryable failures, and treats `ALREADY_EXECUTED` as success. Capture failure after
confirmed execution preserves the started session and moves payment to `MANUAL_REVIEW`.

## API

- `POST /api/v1/stations/{station_id}/reservations`
- `GET /api/v1/reservations/{reservation_id}`
- `POST /api/v1/reservations/{reservation_id}/cancel`
- `POST /api/v1/payments` with `Idempotency-Key`
- `GET /api/v1/payments/{payment_id}`
- `POST /api/v1/payments/webhooks/fake`
- `GET /api/v1/wash-sessions/{session_id}`
- `GET /api/v1/wash-sessions/active`
- development only: `POST /api/v1/dev/fake-payments/{payment_id}/authorize`
- development only: `fail`, `invalid-amount`, `invalid-currency`, and `duplicate-webhook` variants

Clients see their own records. Company members see their company's records. Platform admins see
all records. API errors use `{"error":{"code":"...","message":"..."}}`; internal exceptions
and secrets are not exposed.

## Local startup, migration, and tests

```powershell
Copy-Item .env.example .env
docker compose up --build -d
docker compose exec backend alembic upgrade head
curl.exe http://127.0.0.1:8000/health
curl.exe http://127.0.0.1:8000/ready

docker compose exec backend alembic downgrade -1
docker compose exec backend alembic upgrade head

docker compose run --rm backend ruff check .
docker compose run --rm backend ruff format --check .
docker compose run --rm backend mypy app
docker compose run --rm backend pytest
```

Demonstrate 10 BYN without direct status writes:

```powershell
docker compose exec backend python -m scripts.seed_demo
docker compose exec backend python -m scripts.demo_payment_flow
```

Equivalent authenticated API sequence:

```powershell
$headers = @{ Authorization = "Bearer $accessToken" }
$qr = Invoke-RestMethod "http://127.0.0.1:8000/api/v1/qr/$qrToken"
$reservation = Invoke-RestMethod -Method Post -Headers $headers `
  "http://127.0.0.1:8000/api/v1/stations/$($qr.station.id)/reservations"
$paymentHeaders = $headers + @{ "Idempotency-Key" = [guid]::NewGuid().ToString() }
$body = @{ reservation_id=$reservation.reservation_id; amount_minor=1000; payment_method="fake" } |
  ConvertTo-Json
$payment = Invoke-RestMethod -Method Post -Headers $paymentHeaders -ContentType application/json `
  -Body $body "http://127.0.0.1:8000/api/v1/payments"
Invoke-RestMethod -Method Post `
  "http://127.0.0.1:8000/api/v1/dev/fake-payments/$($payment.payment_id)/authorize"
docker compose exec backend python -m scripts.process_equipment_outbox
Invoke-RestMethod -Headers $headers `
  "http://127.0.0.1:8000/api/v1/payments/$($payment.payment_id)"
```

## Configuration

- `BACKEND_STATION_RESERVATION_TTL_SECONDS=120`
- `BACKEND_PAYMENT_PROVIDER=fake`
- `BACKEND_ALLOW_FAKE_PAYMENT_PROVIDER=true`
- `BACKEND_PAYMENT_CHECKOUT_TTL_SECONDS=600`
- `BACKEND_FAKE_PAYMENT_WEBHOOK_SECRET=...` (development only)
- `BACKEND_EQUIPMENT_PROVIDER=fake`
- `BACKEND_EQUIPMENT_COMMAND_TTL_SECONDS=30`
- `BACKEND_EQUIPMENT_COMMAND_MAX_ATTEMPTS=3`

Production configuration rejects the fake payment provider and an enabled fake-provider flag.

## Known limitations and future integrations

- No bePaid/WEBPAY adapter, credentials, tokenized card vault, fiscal receipt, or reconciliation
  polling is included.
- No real controller protocol, signed gateway transport, telemetry, or real-time billing exists.
- Recovery of a worker that dies after marking a command `DISPATCHED` needs a future lease/reaper.
- Full refunds exist in domain services; partial refunds and an administrative refund API remain.
- Fake/dev endpoints are not production card entry. Flutter and Vue diagnostics were optional and
  were not added so backend completion was not delayed.
