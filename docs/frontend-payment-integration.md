# Frontend payment integration

## Architecture and security boundary

Flutter is the customer client, Vue is the owner/admin browser client, and FastAPI is the only payment authority. Both clients reuse their existing HTTP clients and environment-based API base URLs. Flutter adds a bearer-token interceptor backed by `flutter_secure_storage`; Vue keeps its existing Axios authentication interceptor.

The customer sees one payment method, **Bank card**, with Visa, Mastercard, and BELKART shown as accepted brands. These are labels, not provider choices. The backend selects the configured merchant/provider account and returns the hosted `checkout_url`.

All card entry happens on bePaid's hosted page. AllWashing clients and APIs have no PAN, CVV/CVC, expiry, provider secret, merchant credential, or provider Authorization-header field. The frontend never constructs a provider URL and never treats a browser return value as financial truth.

## Backend endpoints and DTOs

Authentication:

- `POST /api/v1/auth/request-code` — `{ "phone": string }`
- `POST /api/v1/auth/verify-code` — `{ "phone": string, "code": string }`; returns access and refresh tokens

Wash-start payment:

- `POST /api/v1/stations/{station_id}/reservations`
- `POST /api/v1/payments` with `Idempotency-Key`
- `GET /api/v1/payments/{payment_id}`

The reservation response supplies `reservation_id`, station/tariff snapshots, expiry, status, and `allowed_payment_amounts_minor`. The create-payment body contains only:

```json
{
  "reservation_id": "uuid",
  "amount_minor": 500,
  "bonus_amount_minor": 0,
  "payment_method": "BANK_CARD",
  "save_card": false
}
```

The payment response maps the authoritative schema: `payment_id`, `status`, integer `amount_minor`, `bonus_amount_minor`, `card_amount_minor`, `currency`, optional `checkout_url`/`expires_at`, safe station/car-wash summaries, `failure_reason`, and `support_reference_id`.

Active session and top-up:

- `GET /api/v1/wash-sessions/active`
- `GET /api/v1/wash-sessions/{session_id}`
- `GET /api/v1/wash-sessions/{session_id}/top-up-options`
- `POST /api/v1/wash-sessions/{session_id}/top-ups` with `{ "amount_minor": integer }` and `Idempotency-Key`
- `GET /api/v1/wash-sessions/{session_id}/top-ups/{top_up_id}`

`TopUpOptionsResponse` supplies `currency` and `amounts_minor`; amounts are not hardcoded in the UI. `WashSessionTopUpResponse` supplies `id`, `payment_id`, `status`, integer `amount_minor`, `currency`, optional `checkout_url`, and optional `expires_at`.

The read-only Vue admin view uses only existing authorized APIs:

- `GET /api/v1/payments/{payment_id}`
- `GET /api/v1/admin/payments/{payment_id}/refunds`

It is shown only to `PLATFORM_ADMIN` and `SUPER_ADMIN` roles and requires a known payment UUID. There is no unrestricted payment listing or financial mutation UI.

## Wash-start card flow

```mermaid
sequenceDiagram
    actor Customer
    participant App as Flutter
    participant API as AllWashing API
    participant Provider as bePaid hosted checkout
    participant Equipment
    Customer->>App: Open QR station
    App->>API: Create reservation
    API-->>App: Allowed amounts
    Customer->>App: Pay by card
    App->>API: Create payment + stable Idempotency-Key
    API-->>App: payment_id + checkout_url
    App->>Provider: Open checkout_url externally
    Customer->>Provider: Enter card details
    Provider->>API: Authenticated signed webhook
    Provider-->>Customer: Return page
    App->>API: Poll payment_id
    API->>Equipment: Start wash
    API->>Provider: Capture authorization
    API-->>App: PAID
    App-->>Customer: Payment successful
```

The pay button is disabled while a request is active. One UUID is generated for a logical create request and retained across a timeout/retry. A genuinely new controller/payment flow gets a new key; the backend remains the final idempotency guard.

The app launches `checkout_url` with `url_launcher` in `externalApplication` mode. The configured development provider return is `/payments/return` on the Vue origin. That page deliberately ignores `result=success|decline|fail|cancel` and says only to return to the app. Flutter's lifecycle `resumed` event triggers a backend query. The router also has `/payments/{id}/return` as an internal status-recovery route; query flags are never consumed.

The imported mobile package does not yet contain generated Android/iOS platform directories. Registering an HTTPS universal/app link therefore belongs in the platform scaffolding created by `apps/mobile/scripts/setup_windows.ps1`. Lifecycle return and persisted recovery work without trusting a native deep link.

Payment status mapping:

| Backend status | Customer message | Final success? |
|---|---|---|
| `CREATED`, `CHECKOUT_PENDING`, `CUSTOMER_ACTION_REQUIRED` | Waiting for payment | No |
| `AUTHORIZATION_PENDING` | Checking payment | No |
| `AUTHORIZED`, `EQUIPMENT_START_PENDING` | Payment confirmed, starting wash | No |
| `EQUIPMENT_STARTED`, `CAPTURE_PENDING` | Wash started, completing payment | No |
| `PAID` | Payment successful | Yes |
| `CANCEL_PENDING`, `CANCELLED` | Payment cancelled | No |
| `FAILED` | Payment failed | No |
| `MANUAL_REVIEW` | Payment is being checked | No |
| `REFUND_PENDING`, `PARTIALLY_REFUNDED` | Refund is being processed | No |
| `REFUNDED` | Refunded | No |

Polling uses bounded delays of 1, 2, 3, 5, and 8 seconds. Exhaustion displays “still being processed” and never changes the backend status to failed. The user can refresh later. Only the safe `payment_id` is persisted; terminal results clear it. The home screen advertises a recoverable pending payment after restart.

## Active-session top-up

```mermaid
sequenceDiagram
    actor Customer
    participant App as Flutter
    participant API as AllWashing API
    participant Provider as bePaid hosted checkout
    participant Equipment
    App->>API: Get active session and top-up options
    API-->>App: Integer minor-unit options
    Customer->>App: Select amount and top up
    App->>API: Create top-up + stable Idempotency-Key
    API-->>App: top_up_id + checkout_url
    App->>Provider: Open hosted checkout
    Provider->>API: Authenticated signed authorization
    App->>API: Poll top-up status
    API->>Equipment: ADD_CREDIT
    API->>Provider: Capture authorization
    API-->>App: SETTLED + refreshed session credit
    App-->>Customer: Credit added successfully
```

Only `STARTED`, `ACTIVE`, and `PAUSED` sessions enable top-up. The UI fetches amounts from the backend and converts integer minor units for display without floating-point calculations. It disables repeated submission while active, uses a stable UUID idempotency key, and handles HTTP 409 as an already-active workflow rather than creating another one. The safe persisted recovery context contains only `session_id` and `top_up_id`.

Top-up status mapping:

| Backend status | Customer message | Final success? |
|---|---|---|
| `CREATED`, `PAYMENT_PENDING`, `CUSTOMER_ACTION_REQUIRED` | Complete card payment | No |
| `AUTHORIZED`, `CREDIT_PENDING` | Adding credit | No |
| `CREDIT_APPLIED`, `CAPTURE_PENDING` | Credit added, completing payment | No |
| `SETTLED` | Credit added successfully | Yes |
| `CANCEL_PENDING`, `CANCELLED` | Top-up cancelled | No |
| `FAILED` | Top-up failed | No |
| `MANUAL_REVIEW` | Top-up is being checked | No |

## Local development

API/Web URLs are environment based:

- Windows desktop/browser: `VITE_API_BASE_URL=http://localhost:8000`
- Android emulator: `flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000`
- Android device over USB: `adb reverse tcp:8000 tcp:8000`, then use `http://127.0.0.1:8000`
- Physical device over Wi-Fi: use the development computer's LAN IPv4 address and permit the port through the firewall

The backend already defaults development CORS to the explicit origins `http://localhost:5173,http://localhost:8080`. Production must enumerate its HTTPS origins; do not use wildcard credential CORS.

Run locally:

```powershell
docker compose up -d postgres redis backend gateway
curl.exe http://localhost:8000/health
curl.exe http://localhost:8000/ready

cd apps/mobile
flutter pub get
flutter analyze
flutter test

cd ../web
npm ci
npm test
npm run build
```

## Fake provider and real bePaid sandbox

The deterministic fake provider is suitable for development and integration tests. Its trusted webhook/equipment/capture tests prove the backend transitions to `PAID`; declined, definitive equipment failure, unknown equipment outcome, ambiguous capture, and top-up ambiguity remain covered by backend security/integration suites. Frontend state tests prove that only `PAID`/`SETTLED` render success.

For a real sandbox run, configure secrets only in an uncommitted backend environment:

```dotenv
BACKEND_PAYMENT_PROVIDER=bepaid
BACKEND_PAYMENT_PROVIDER_MODE=sandbox
BACKEND_PAYMENT_RETURN_BASE_URL=https://public.example/payments/return
BACKEND_PAYMENT_WEBHOOK_BASE_URL=https://public.example/api/v1/payments/webhooks
BEPAID_SANDBOX_SHOP_ID=...
BEPAID_SANDBOX_SECRET_KEY=...
BEPAID_SANDBOX_PUBLIC_KEY=...
```

The return and webhook URLs must be publicly reachable HTTPS endpoints. Configure the merchant/provider-account binding and use bePaid's sandbox cards on the hosted page. No bePaid secret belongs in Flutter, Vue, a committed `.env`, logs, screenshots, or client build arguments. Visa/Mastercard/BELKART acceptance must not be claimed as transaction-tested until those sandbox credentials and test transactions have actually been used.
