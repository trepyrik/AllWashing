# Payment security foundation

## Scope

This foundation prepares AllWashing for a future acquiring adapter. It does not integrate an
acquirer, does not collect card data, and does not claim PCI DSS compliance. Sprint 3
reservations, payment states, webhook inbox, wash sessions, equipment outbox, fake providers,
and audit records remain the business workflow.

## Trust boundaries

```mermaid
flowchart TB
    Mobile[Mobile App]
    HostedUI[Payment Provider Hosted UI]
    Backend[AllWashing Backend]
    ProviderAPI[Payment Provider API]
    Provider[Payment Provider]

    Mobile -->|no card data to AllWashing| HostedUI
    Mobile -->|payment request: reservation and idempotency key| Backend
    Backend -->|server-to-server request| ProviderAPI
    Provider -->|signed or authenticated webhook| Backend
    Mobile -.->|return or deep link is display-only, never proof of payment| Backend
```

The mobile app is untrusted for payment outcome, amount policy, provider selection, and merchant
account selection. It may select only a server-advertised prepayment amount. The backend locks the
reservation, validates the tariff snapshot and allowed amount, chooses the configured provider and
provider account, and creates the authorization server-to-server.

Only a verified provider webhook may move an authorization-pending payment to `AUTHORIZED` and
create the initial wash session/equipment command. A browser return, mobile deep link, or client
claim cannot transition payment state.

## Sensitive-data policy

AllWashing must never intentionally collect or persist:

- PAN or a full bank-card number;
- CVV/CVC, PIN, magnetic-stripe or track data;
- 3-D Secure passwords or OTP values;
- authorization headers, API secrets, webhook signatures, or raw provider credentials.

Provider-hosted UI is responsible for card entry and cardholder authentication. Card form fields
must not be added to an AllWashing API schema or screen that submits to AllWashing.

The following metadata may be retained when a provider returns it safely and the business needs it:

- provider payment and token IDs;
- a masked PAN such as `**** **** **** 1234`;
- card brand and, when required, expiration month/year;
- provider status and payment timestamps.

Webhook envelopes are durably recorded by the existing inbox. Before persistence, the defensive
storage sanitizer recursively replaces prohibited values with `[REDACTED]`. The provider adapter
must also map the signed payload into `VerifiedWebhookEvent`; provider-specific response objects
must not enter payment-domain services.

## Provider abstraction

`PaymentProvider` exposes only provider-neutral operations and DTOs:

- `create_authorization` -> `AuthorizationResult`;
- `capture` -> `CaptureResult`;
- `void_authorization` -> `VoidResult`;
- `refund` -> `RefundResult`;
- `get_payment_status` -> `ProviderPaymentStatus`;
- `verify_and_parse_webhook` -> `VerifiedWebhookEvent`.

Every outbound operation receives a server request ID. Results may return a provider request ID,
which is safe correlation metadata. Merchant-account identity comes only from server configuration
or the adapter result, never from `PaymentCreate`.

The current factory exposes only `FakePaymentProvider`. A non-fake provider name can be validated
as configuration groundwork, but readiness reports that its adapter is unavailable. In production,
the application fails startup until a configured adapter actually exists.

## Environment separation and production guards

Supported application environments are `development`, `test`, `staging`, and `production`.
Provider modes are `sandbox` and `production`. The backend uses its existing `BACKEND_` prefix for
payment settings; `APP_ENV`, `BACKEND_APP_ENV`, and legacy `BACKEND_ENV` are accepted for the
application environment.

| Setting | Purpose |
| --- | --- |
| `APP_ENV` | Application environment |
| `BACKEND_PAYMENT_PROVIDER` | Server-selected adapter name |
| `BACKEND_PAYMENT_PROVIDER_MODE` | `sandbox` or `production` credential boundary |
| `BACKEND_PAYMENT_RETURN_BASE_URL` | Provider-hosted UI return destination |
| `BACKEND_PAYMENT_WEBHOOK_BASE_URL` | Provider webhook destination |
| `BACKEND_PAYMENT_HTTP_TIMEOUT_SECONDS` | Read/write timeout |
| `BACKEND_PAYMENT_CONNECT_TIMEOUT_SECONDS` | Connect/pool timeout |
| `BACKEND_PAYMENT_MAX_RETRIES` | Controlled retry ceiling |
| `BACKEND_PAYMENT_RECONCILIATION_ENABLED` | Enables future reconciliation processing |
| `BACKEND_ALLOW_FAKE_PAYMENT_PROVIDER` | Explicit fake-provider gate |

Startup validation enforces all of the following:

- fake provider configuration is rejected in production;
- enabling the fake-provider gate is rejected in production;
- sandbox mode is rejected in production;
- production mode is rejected in tests;
- production return and webhook URLs must use HTTPS;
- non-fake providers require return/webhook URLs, API credentials, and a webhook secret;
- fake mode requires an environment-injected fake webhook secret;
- unsupported adapters fail production startup closed.

`.env.example` contains only development values, empty credential variables, and replaceable
placeholders. Real secrets must never be committed.

## Secret handling

Secrets continue to be injected through environment variables for this task. Pydantic `SecretStr`
is used for the application signing secret and payment credentials. Secret fields are excluded from
Pydantic serialization and representation. Application code can reveal them only through the
central functions in `app.core.secrets`.

Credentials must never be included in API responses, `/health`, `/ready`, OpenAPI examples,
exceptions, audit data, or logs. A cloud secret manager and credential rotation automation are
deliberately deferred.

## Logging and correlation

The global structured-logging pipeline recursively redacts keys that represent authorization,
API keys, secrets, tokens, passwords, card numbers/PAN, CVV/CVC, PIN, OTP, credentials, and
signatures. Redaction applies at every nesting level and does not mutate the source object.

Business correlation identifiers remain visible:

- `request_id` and `provider_request_id`;
- `payment_id` and `provider_payment_id`;
- `provider_event_id`/webhook event ID;
- `reservation_id`, `wash_session_id`, and `station_id`.

HTTP middleware validates or generates `X-Request-ID`, binds it to structured-log context, and
returns it in the response. Provider calls forward the request ID; payment logs add the relevant
business and provider IDs without request bodies or credentials.

## Hardened provider HTTP behavior

The provider-neutral HTTP client uses explicit connect, pool, read, and write timeouts, verifies TLS
certificates, and has no unbounded wait. It never disables certificate validation.

Retries are bounded by `BACKEND_PAYMENT_MAX_RETRIES`. Safe reads may retry. An unsafe method such
as `POST` retries only when the adapter supplies an idempotency key with provider-supported
semantics. Provider request/response bodies and URLs are not logged by the foundation.

HTTP failures map to provider-neutral categories:

| Category | Meaning |
| --- | --- |
| `ProviderTimeoutError` | Explicit timeout expired; outcome may be unknown |
| `ProviderConnectionError` | Transport connection failed; outcome may be unknown |
| `ProviderAuthenticationError` | Provider rejected server credentials |
| `ProviderValidationError` | Provider rejected the server request shape |
| `ProviderRejectedError` | Business/payment rejection |
| `ProviderTemporaryError` | Retryable provider status exhausted its retry budget |
| `ProviderProtocolError` | Invalid or unexpected provider protocol response |

Errors contain only a safe category and optional provider request ID. Raw provider bodies and
secrets are not attached or returned through the public API.

## Failure semantics and reconciliation

A timeout, connection loss, temporary response, or invalid protocol does not prove that an
operation failed. An ambiguous authorization, capture, void, or refund moves the payment to
`MANUAL_REVIEW` (or leaves a refund pending) with a safe reason and audit correlation. It is never
silently translated to `FAILED`.

`BACKEND_PAYMENT_RECONCILIATION_ENABLED` reserves the runtime switch for the next adapter task.
Automated polling is not implemented here; until it is, ambiguous operations require manual review.
Equipment-start capture errors are caught and committed as review state so the database does not
roll back the record of an equipment side effect.

## Payment and webhook invariants

1. The mobile client cannot mark a payment paid; server-owned payment fields are forbidden input.
2. The mobile client cannot choose a provider or provider merchant account.
3. The reservation locks the server tariff snapshot; only server-advertised payment amounts pass,
   and an idempotency key cannot be reused with a changed amount.
4. Capture validation rejects an amount greater than the authorized card amount.
5. Refund validation rejects an amount greater than the captured refundable balance.
6. Redirects and deep links cannot transition `AUTHORIZATION_PENDING` to `PAID` or start equipment.
7. Equipment starts only after a verified provider authorization event passes payment, amount,
   currency, and provider-account checks.
8. Provider event IDs are unique per provider; duplicates return accepted without repeating a wash
   session, equipment command, or another business side effect.
9. Provider timeouts preserve ambiguous state rather than marking payment failed.
10. Ambiguous provider state goes to reconciliation/manual review.

The Sprint 3 webhook inbox remains the source of webhook idempotency. It stores the sanitized raw
envelope before processing, records signature validity and rejection reason, locks the matching
payment, validates amount/currency/account, and only then performs the existing trusted transition.

## Health and readiness

`/health` exposes service liveness only. `/ready` validates local configuration and dependencies; it
does not authorize, capture, refund, or make any payment-provider request. Development may return a
safe explanation such as “configured adapter unavailable.” Production rejects invalid configuration
at startup and does not expose credential values.

## Provider responsibilities

The eventual acquirer remains responsible for hosted card entry, PCI-scoped card processing,
3-D Secure/cardholder authentication, tokenization, cryptographic webhook authentication,
provider-side idempotency, and authoritative transaction status. AllWashing remains responsible for
server-side amount/account selection, state transitions, webhook deduplication, reconciliation,
safe logs, audit correlation, and equipment gating.

## Next acquiring-provider task

The next task may add one concrete sandbox/production adapter, provider-specific request mapping
inside the integration package, authenticated webhook routing, status reconciliation, credential
rotation/runbooks, and provider contract tests. It must reuse these DTOs, error categories, timeout
and retry policy, redaction, correlation, and production guards rather than adding provider details
to domain services.
