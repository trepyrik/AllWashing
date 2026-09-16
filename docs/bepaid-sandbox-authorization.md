# bePaid sandbox hosted authorization

## Scope and trust boundary

AllWashing uses bePaid's provider-hosted checkout rather than the direct card API. The backend
creates a checkout token and returns a validated provider URL; the customer enters payment-card
credentials only in the bePaid hosted UI.

**CARD DATA NEVER PASSES THROUGH ALLWASHING.** AllWashing must not receive or store PAN, CVV/CVC,
PIN, 3DS credentials, or raw card-form fields. Card blocks that appear in status responses are
discarded while normalizing the response.

This implementation is sandbox-only. Both application configuration and the adapter reject
production mode. It is not a production-payment implementation and makes no claim of PCI DSS
compliance.

## Official API contract

The adapter follows the current official bePaid documentation:

- Hosted checkout creation: `POST https://checkout.bepaid.by/ctp/api/checkouts`,
  `X-API-Version: 2`, HTTP Basic authentication with Shop ID and Secret Key, and
  `transaction_type=authorization`.
- Checkout-token query: `GET https://checkout.bepaid.by/ctp/api/checkouts/{token}` with API v2.
- Transaction-UID query: `GET https://gateway.bepaid.by/transactions/{uid}` with API v3.

References: [checkout-token creation](https://docs.bepaid.by/en/integration/widget/payment_token/),
[checkout-token query](https://docs.bepaid.by/en/integration/widget/query/),
[transaction status query](https://docs.bepaid.by/en/integration/card_api/transactions/status_query/),
[Shop ID/Secret authentication](https://docs.bepaid.by/en/using_api/id_key/),
[test mode](https://docs.bepaid.by/en/using_api/testing/), and
[API v3](https://docs.bepaid.by/en/using_api/api_v3/).

Authorization reserves/authorizes funds; it is not a payment capture. Capture is deliberately not
implemented in this task.

## Routing and credential resolution

`PaymentAccountResolver` chooses the active account already bound to the company/car wash. Its
opaque `credential_reference` is passed to `PaymentCredentialResolver`. For development and test,
the configured reference (default `bepaid/sandbox/demo`) maps server-side environment values:

- `BEPAID_SANDBOX_SHOP_ID`
- `BEPAID_SANDBOX_SECRET_KEY`
- `BEPAID_SANDBOX_PUBLIC_KEY`

Values are never stored in PostgreSQL. `BePaidCredentials` excludes both identity and secret fields
from serialization; the secret is also excluded from `repr`. The resolved Shop ID must equal the
selected account's `external_merchant_id`, otherwise routing fails closed. Health/readiness only
reports availability and never returns credential values.

## Checkout creation

The server supplies every security-relevant field: integer minor-unit amount, `BYN`, test mode,
`authorization`, the internal payment UUID as `tracking_id`, expiration, and callback URLs. The
expiration is the same timezone-aware deadline used by the local checkout TTL. Mobile input cannot
provide a provider, merchant, callback URL, test flag, transaction type, or credential.

Return URLs are derived from `PAYMENT_RETURN_BASE_URL`; notification is derived from
`PAYMENT_WEBHOOK_BASE_URL` and points at the signed `/bepaid` webhook path. Both configured bases
must use HTTPS. See [Trusted bePaid authorization webhook](bepaid-signed-webhook.md).

Before returning a checkout URL, the adapter requires HTTPS, no user information, the standard HTTPS
port, and the exact allowlisted host `checkout.bepaid.by`. This prevents a malformed provider reply
from becoming an open redirect.

```mermaid
sequenceDiagram
    participant Mobile
    participant AllWashing
    participant Account as PaymentAccountResolver
    participant Credentials as CredentialResolver
    participant Checkout as bePaid Checkout
    participant Hosted as bePaid Hosted UI

    Mobile->>AllWashing: Create payment (Idempotency-Key)
    AllWashing->>Account: Resolve bound sandbox account
    Account-->>AllWashing: PaymentProviderAccount
    AllWashing->>Credentials: Resolve opaque credential_reference
    Credentials-->>AllWashing: Secret-safe BePaidCredentials
    AllWashing->>Checkout: Create test authorization checkout
    Checkout-->>AllWashing: token + redirect_url
    AllWashing-->>Mobile: provider-neutral checkout_url
    Mobile->>Hosted: Open validated checkout_url
    Note over Mobile,Hosted: Card data is entered only in the provider-hosted UI
```

## State and idempotency

Local creation proceeds through `CREATED -> CHECKOUT_PENDING -> CUSTOMER_ACTION_REQUIRED` for a
successful hosted-token response. Creating the token never marks the transaction `AUTHORIZED` and
never starts equipment. The existing AllWashing idempotency record is authoritative: replaying the
same valid request returns the stored checkout data without another bePaid POST.

The hosted checkout POST is sent exactly once. bePaid documents `RequestID` idempotency for direct
host-to-host transaction requests, but not for hosted checkout-token creation. Consequently the
adapter does not treat a correlation ID as a provider idempotency key and does not retry an ambiguous
timeout. The existing payment service records such outcomes as `MANUAL_REVIEW` for later
reconciliation instead of risking duplicate checkouts. Safe GET status queries retain the hardened
HTTP client's bounded retry policy.

## Read-only status normalization

Before a transaction UID exists, lookup uses the checkout token. Once a UID is known, lookup may use
the gateway transaction endpoint. Results are normalized as customer action/pending, authorized,
failed, expired, or unknown. Successful authorization is accepted only after matching the expected
tracking ID, amount, `BYN` currency, sandbox `test` flag, authorization type, and—where returned by
the checkout endpoint—the selected Shop ID. Mismatch raises a provider validation error and can
never authorize equipment.

Status lookup is read-only in this task. It does not transition the payment domain state.

## Current boundaries

This branch supports sandbox hosted authorization together with the existing durable capture, void,
full-refund, settlement, and provider-status reconciliation workflows. Those workflows are described
in [bePaid capture and void](bepaid-capture-void.md), [refund execution](bepaid-refund-execution.md),
and [payment reconciliation](payment-provider-reconciliation.md).

Production acquiring, saved-card/tokenization flows, Apple Pay, Google Pay, cloud secret loading,
credential rotation, and acquiring failover remain outside this sandbox-only adapter. Unsupported
provider capabilities raise an explicit error and never fall back to the fake provider. See
[bePaid sandbox acceptance](bepaid-sandbox-acceptance.md) for the local and real-sandbox runbooks.
