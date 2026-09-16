# bePaid sandbox acceptance

AllWashing uses bePaid hosted checkout. The browser is redirected to the provider page; AllWashing
does not render or proxy card fields. PAN, CVV/CVC, PIN, 3-D Secure values, and raw provider payloads
must never enter the application or its logs.

## Local fake mode

Normal development remains credential-free and deterministic:

```dotenv
BACKEND_PAYMENT_PROVIDER=fake
BACKEND_PAYMENT_PROVIDER_MODE=sandbox
BACKEND_ALLOW_FAKE_PAYMENT_PROVIDER=true
```

Start the existing stack with `run-local.cmd`. The fake payment routes are development-only and are
not registered as a production capability. Mocked provider tests use `httpx.MockTransport`; they do
not contact bePaid.

## bePaid sandbox configuration

Put values only in an ignored local `.env`, environment variables, or a secret manager:

```dotenv
BACKEND_PAYMENT_PROVIDER=bepaid
BACKEND_PAYMENT_PROVIDER_MODE=sandbox
BACKEND_PAYMENT_RETURN_BASE_URL=https://customer.example.test/payments/return
BACKEND_PAYMENT_WEBHOOK_BASE_URL=https://api.example.test/api/v1/payments/webhooks
BEPAID_SANDBOX_SHOP_ID=...
BEPAID_SANDBOX_SECRET_KEY=...
BEPAID_SANDBOX_PUBLIC_KEY=...
```

The three bePaid values are required when `bepaid` is selected. Startup fails clearly if they are
missing. The adapter is sandbox-only and rejects production mode; production must use an explicitly
configured non-fake production provider and HTTPS callbacks. Values are never printed, serialized,
stored in PostgreSQL, or sent to Flutter/Vue.

The webhook base URL must be publicly reachable HTTPS and must not include the final provider path;
the adapter appends `/bepaid`. Register this exact endpoint in bePaid:

```text
https://<public-backend-host>/api/v1/payments/webhooks/bepaid
```

Expose only the backend callback when a tunnel is required. Do not expose PostgreSQL, Redis, Swagger,
admin diagnostics, or other development endpoints. A quick tunnel can be started with:

```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```

Use a second tunnel for `http://127.0.0.1:8080` only when the hosted return page must be reachable
from a different device. Never commit tunnel hostnames or credentials.

## Trusted lifecycle

The server derives amount and currency from the immutable payment purpose snapshot. The customer
cannot choose the provider, merchant, callback URL, amount, currency, parent UID, or operation ID.
The flow is:

```text
payment created
  -> hosted authorization
  -> authenticated + RSA-signed webhook
  -> AUTHORIZED
  -> START_SESSION or ADD_CREDIT
  -> CAPTURE on confirmed equipment success
  -> PAID / SETTLED
```

Definitive equipment non-start queues exactly one VOID and ends in `CANCELLED`. An ambiguous
equipment result queues neither capture nor void and enters `MANUAL_REVIEW`. Capture, void, and
refund mutations use durable `PaymentProviderOperation` records and their persisted `RequestID`.
Ambiguous mutation responses are reconciled with provider GET/status queries before any controlled
retry. The browser return is UX only and never proves payment.

The webhook requires bePaid HTTP Basic authentication, the `Content-Signature` RSA signature over
the exact raw body, matching shop/account, tracking ID, amount, currency, `test=true`, and the
expected authorization state. Its durable inbox and business uniqueness constraints make replayed
events safe. Invalid or unauthenticated callbacks cannot start equipment.

## Supported purpose flows

- Wash payment: authorization -> one `START_SESSION` -> capture -> `PAID`.
- Subscription purchase: server-priced hosted authorization -> capture -> `ACTIVE`; no equipment
  command.
- Active-session top-up: authorization -> one `ADD_CREDIT` -> capture -> `SETTLED`; duplicate credit
  is rejected by durable idempotency.
- Full refund: administrator-approved, server-bound to the successful capture, idempotent, and
  reconciled. Partial or arbitrary customer-selected refunds are not supported.

Saved-card UI remains unavailable until the merchant/acquirer capability and provider contract are
confirmed. No fake card-token UX is exposed.

## Acceptance commands

Run the mocked/local checks from the backend container:

```powershell
docker compose run --rm --no-deps backend pytest -q
docker compose run --rm --no-deps backend python -m scripts.process_payment_reconciliation --once
```

Then run the existing Flutter/Vue regression suites and the fake-provider browser flow. Keep the
normal stack in fake mode unless deliberately switching the local environment to bePaid sandbox.

## Real sandbox result policy

A real acceptance requires locally configured sandbox credentials and a reachable HTTPS webhook.
Use only bePaid's official sandbox card values on the hosted page; never store them in AllWashing.
Record provider/application states and operation IDs, not card details.

If credentials or a tunnel are absent, report exactly:

```text
REAL BEPAID SANDBOX = NOT RUN
reason: sandbox credentials or public HTTPS webhook not configured
```

Do not convert mocked provider tests or local fake payments into a real sandbox PASS.
