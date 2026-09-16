# Trusted bePaid authorization webhook

## Scope and source of truth

AllWashing accepts sandbox authorization notifications at:

`POST /api/v1/payments/webhooks/bepaid`

The implementation follows the current official bePaid documentation for
[webhook notifications](https://docs.bepaid.by/en/using_api/webhooks/),
[authorization responses](https://docs.bepaid.by/en/integration/card_api/transactions/authorization/),
[transaction statuses](https://docs.bepaid.by/en/integration/card_api/statuses/), and
[Shop ID/Secret authentication](https://docs.bepaid.by/en/using_api/id_key/).

bePaid documents HTTP Basic authentication using the Shop ID and Secret Key, and a Base64
`Content-Signature` containing an RSA signature over the exact raw request body using SHA-256. The
implementation uses `cryptography` RSA PKCS#1 v1.5 verification, matching the documented OpenSSL
verification semantics. JSON is not parsed or reconstructed before verification.

This endpoint is sandbox-only. It is not production-ready and makes no PCI DSS compliance claim.

## Trust boundary

The processing order is fixed:

1. Require JSON content type and enforce the configured body limit (256 KiB by default).
2. Read the request body once as bytes.
3. Parse only the Basic header to obtain the candidate Shop ID.
4. Resolve exactly one active bePaid sandbox account by external merchant identity.
5. Resolve that account's opaque credential reference server-side.
6. Constant-time compare the Basic Shop ID and Secret Key.
7. Verify `Content-Signature` against the untouched bytes with the account public key.
8. Parse JSON and validate its transaction shape.
9. Persist a sanitized inbox event and execute controlled domain transitions in one transaction.

Neither a mobile return URL nor any client-provided status can authorize a payment.

**NO VERIFIED WEBHOOK = NO EQUIPMENT START.**

```mermaid
sequenceDiagram
    participant bePaid
    participant Webhook as AllWashing webhook
    participant Basic as Basic Auth verification
    participant RSA as RSA raw-body verification
    participant Inbox as PaymentEvent inbox
    participant Validation as Payment validation
    participant State as PaymentStateMachine
    participant Session as WashSession
    participant Outbox as Equipment outbox

    bePaid->>Webhook: POST raw JSON + Basic + Content-Signature
    Webhook->>Basic: Resolve sandbox account and compare credentials
    Basic->>RSA: Authenticated account + exact raw bytes
    RSA->>Inbox: Verified, parsed, sanitized event
    Inbox->>Validation: Lock payment by tracking_id
    Validation->>State: Confirm trusted authorization
    State->>Session: Create session idempotently
    Session->>Outbox: Queue START_SESSION
```

## Verification configuration

Sandbox credentials remain outside PostgreSQL and are resolved through `PaymentCredentialResolver`:

- `BEPAID_SANDBOX_SHOP_ID`
- `BEPAID_SANDBOX_SECRET_KEY`
- `BEPAID_SANDBOX_PUBLIC_KEY`

The public key is verification material obtained from the bePaid back office. It may be configured
as PEM or Base64 DER. It is not a private key, but it is excluded from API/config serialization and
readiness output because changing it changes who can authenticate notifications. AllWashing never
stores a provider private key.

Inbound routing does not use a default merchant. The Basic username must select exactly one account
with provider `bepaid`, mode `SANDBOX`, status `ACTIVE`, and matching `external_merchant_id`. The
authenticated account must then equal the immutable account already bound to the payment.

## Validation and state changes

Only `transaction.type=authorization` is actionable. A successful authorization additionally
requires:

- `tracking_id` equal to the internal payment UUID;
- integer `amount` equal to `card_amount_minor`;
- exact payment currency (`BYN` currently);
- `test=true`;
- the authenticated account equal to `payment.provider_account_id`;
- an unchanged provider transaction UID; and
- an expected pre-authorization state.

A trusted success transitions `CUSTOMER_ACTION_REQUIRED` or `AUTHORIZATION_PENDING` through
`AUTHORIZED`, then reuses the existing service to create one `WashSession` and one idempotent
`START_SESSION` outbox command. No equipment network call occurs in the webhook transaction. The
worker rechecks that the payment is still `EQUIPMENT_START_PENDING` before execution and cancels stale
commands.

Trusted `failed` authorization notifications move an eligible payment to `FAILED` without creating a
session. `incomplete` remains non-final and non-authorized. Unknown statuses and non-authorization
transaction types are stored as safely rejected diagnostics and return success because retrying the
same valid notification cannot make it actionable.

Amount, currency, sandbox-mode, account, UID, or state conflicts move the identified payment to
`MANUAL_REVIEW` and never create a new equipment command. Repeated success for an already valid later
state is idempotent and never reverses `PAID` or duplicates business effects.

## Transaction UID and migration 0005

The checkout token and the later gateway transaction UID are different provider identifiers.
Migration `0005` therefore adds the neutral `provider_transaction_id` field rather than overwriting
`provider_payment_id`. The first fully validated authorization notification binds the UID. ORM and
database triggers prevent a non-null UID from being silently replaced.

## Inbox idempotency and sanitization

The event ID is a SHA-256 fingerprint of the authenticated provider-account ID and exact raw body.
The existing database uniqueness constraint on `(provider, provider_event_id)` provides durable event
deduplication. Payment row locking plus existing unique WashSession and equipment-command keys provide
business idempotency for semantically equal notifications whose JSON bytes differ.

Raw wire bytes are used in memory only. `PaymentEvent.raw_payload` contains a sanitized allowlist—not
the raw payload:

- raw-body SHA-256 digest;
- UID, transaction type, status, tracking ID, integer amount, currency, and test flag.

Card blocks, tokens, holder names, BIN, customer data, billing addresses, device identifiers, browser
fingerprints, authentication headers, and signatures are discarded. Logs likewise contain only safe
business identifiers and the signature-valid boolean.

## HTTP response and retry strategy

- Fully processed or duplicate event: `200`.
- Signed event placed in manual review or safely ignored as unsupported: `200`; another delivery
  cannot repair it.
- Invalid/missing Basic credentials or signature: generic `401`, without revealing which check failed.
- Invalid content type/body size/payload: non-2xx.
- Temporary credential/configuration or internal failure: non-2xx so bePaid retries.

bePaid documents two Checkout retries and up to fifteen card-transaction notification retries after a
non-200 response, with increasing randomized intervals. Durable deduplication therefore does not rely
on process memory.

The application applies a conservative body limit before cryptographic work. Production deployment
must also enforce rate and concurrency protection at the reverse proxy/WAF without unpredictably
blocking legitimate bePaid retries.

## Current boundaries

Checkout-token expiration notifications use a different top-level payload and remain deferred;
authorization transaction trust is the inbound provider flow enabled here. Capture, void, refunds,
and reconciliation are implemented as outbound durable operations described in the linked payment
runbooks. Production mode, saved cards, wallets, secret-manager integration, key rotation workflow,
and acquiring failover remain out of scope for this sandbox integration.
