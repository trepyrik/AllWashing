# Payment provider account routing

## Trust boundary

Merchant selection is a server-owned decision. The payment request identifies an existing
reservation; the backend follows that reservation's station, car wash, and company before it
selects a payment-provider account.

**The mobile client never selects the merchant account.** It also cannot select a company,
provider, provider mode, credential reference, or receiving bank account. These fields are not
part of the mobile payment schema.

```mermaid
flowchart TD
    U[Mobile User]
    S[Wash Station]
    W[Car Wash]
    C[Company]
    R[Payment Account Resolver]
    A[Payment Provider Account]
    P[Payment Provider]

    U -->|station/reservation only| S
    S --> W
    W --> C
    C --> R
    W --> R
    R --> A
    A --> P
```

Every account belongs to one company. An optional `car_wash_id` scopes it to a wash in that same
company; the database uses a composite foreign key and the service repeats the tenant check.

## Deterministic routing

The resolver considers only the provider configured for the running backend and only an account
mode matching the runtime payment mode.

1. Use the single `ACTIVE` account scoped to the reservation's car wash.
2. If there is no active wash account, use the single `ACTIVE` company account marked default.
3. Otherwise fail with a safe domain error.

An active wash account in the wrong mode blocks routing rather than causing a merchant fallback.
The resolver never chooses the first row, another company's account, a platform merchant, or a
different provider. There is no automatic acquiring-provider failover.

Partial unique indexes prevent more than one active wash route or more than one active company
default for a provider and mode. Company-row locks serialize lifecycle and default changes; the
indexes remain the final concurrency guard.

## Lifecycle and environment isolation

Accounts begin as `PENDING`. `ACTIVE` accounts may be routed, `SUSPENDED` accounts are temporarily
ineligible, and `DISABLED` accounts cannot be reactivated. Records are retained for payment
history.

Account modes are `SANDBOX` and `PRODUCTION`. Production application configuration requires a
production account. Development, test, and staging reject production payment mode, and the fake
adapter is forbidden in production. A mode mismatch produces a safe routing failure.

## Credential references

PostgreSQL stores only an opaque `credential_reference`; it does not store provider API keys,
tokens, passwords, private keys, or webhook secrets. A provider-neutral credential-resolver
protocol turns that reference into secret-safe values at adapter construction time. The current
in-memory resolver contains clearly fake development/test entries only. Cloud secret-manager
integration is deferred.

Resolved secret fields are excluded from Pydantic serialization and representation. Resolver
errors do not include either the reference or a credential. Credential values and references are
not written to structured logs, audits, health checks, or readiness responses.

## RBAC, visibility, and audit

Only `PLATFORM_ADMIN` and `SUPER_ADMIN` may create, update, activate, suspend, disable, or change
the default account. The explicit PATCH schema changes only the credential reference. Company,
provider, provider mode, wash scope, and external merchant identity are immutable through the
administrative API; a different merchant requires a new account.

An owner who belongs to the company can read a sanitized wash-level configuration status. It
contains only whether routing is configured, provider, mode, status, and whether the account is a
wash override. It excludes the credential reference, external merchant ID, and internal account
ID. Customers cannot access either admin or owner configuration routes.

Lifecycle changes emit these audit events without credential references or external merchant
identifiers:

- `PAYMENT_ACCOUNT_CREATED`
- `PAYMENT_ACCOUNT_ACTIVATED`
- `PAYMENT_ACCOUNT_SUSPENDED`
- `PAYMENT_ACCOUNT_DISABLED`
- `PAYMENT_ACCOUNT_DEFAULT_CHANGED`
- `PAYMENT_ACCOUNT_UPDATED`

## Immutable payment binding and compatibility

New payments store the resolved `PaymentProviderAccount.id` in
`PaymentTransaction.provider_account_id` before provider authorization. The application and a
database trigger reject rebinding after insertion, so later default changes cannot reroute an
existing payment.

Sprint 3 used `provider_account_id` for a provider-visible string. Migration `0004` preserves
those values by renaming that column to `provider_merchant_id`, then adds the UUID account binding
under `provider_account_id`. Historical Sprint 3 rows remain valid with a nullable UUID binding;
new application-created payments always bind one. The string is an identity snapshot, not a
credential.

When a future provider webhook includes merchant identity, the provider-neutral validation helper
compares it with the `external_merchant_id` on the account bound to the payment. A mismatch moves
the payment to manual review through the existing webhook rules.

## Known limitations and future work

This layer includes no real acquirer calls, real credentials, card entry or tokenization, real
provider signature formats, cloud secret manager, reconciliation worker, automatic provider
failover, or owner self-service onboarding. A future provider-onboarding workflow must validate
external merchant ownership, provision credential references outside PostgreSQL, verify callbacks,
and activate the account through audited platform-admin operations.
