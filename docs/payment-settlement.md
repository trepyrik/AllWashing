# Customer payment and merchant settlement

Customers enter card details only on the hosted bePaid checkout. AllWashing creates an authorization using a backend-only merchant account binding, accepts state changes only from verified provider evidence, and durably performs capture/void/refund operations. A browser return is untrusted and only triggers status recovery.

The merchant receiving/settlement account is configured during acquiring/provider onboarding. It is not a personal payment card and is not collected by Flutter, Vue, or an AllWashing API. The product has no `recipient_card_number`, payout-card, PAN, CVV, or expiry field. Safe opaque merchant/account identifiers and backend secret-store references are the only application-side settlement configuration.

Sandbox transactions do not move real money. Production requires approved merchant onboarding and provider-side settlement/payout configuration; this repository does not claim acquiring approval.

For local bePaid sandbox work, the exact webhook route is:

```text
POST /api/v1/payments/webhooks/bepaid
```

Required backend-only settings are:

```text
BACKEND_PAYMENT_PROVIDER=bepaid
BACKEND_PAYMENT_PROVIDER_MODE=sandbox
BEPAID_SANDBOX_SHOP_ID
BEPAID_SANDBOX_SECRET_KEY
BEPAID_SANDBOX_PUBLIC_KEY
BACKEND_PAYMENT_RETURN_BASE_URL
BACKEND_PAYMENT_WEBHOOK_BASE_URL
```

`BACKEND_PAYMENT_WEBHOOK_BASE_URL` is the base `/api/v1/payments/webhooks`; the bePaid adapter appends/uses the actual signed endpoint according to existing configuration. Use only HTTPS public callback addresses. Do not commit a temporary hostname.

`cloudflared` was not present during this task. After installing it from Cloudflare’s official package, start separate development-only quick tunnels for the callback backend and the browser return page (two terminals):

```powershell
cloudflared tunnel --url http://127.0.0.1:8000
cloudflared tunnel --url http://127.0.0.1:8080
```

Set `BACKEND_PAYMENT_WEBHOOK_BASE_URL=https://<backend-host>/api/v1/payments/webhooks` and `BACKEND_PAYMENT_RETURN_BASE_URL=https://<web-host>/payments/return`, then restart only the backend. Register `https://<backend-host>/api/v1/payments/webhooks/bepaid` in bePaid sandbox and use provider sandbox card data only on the hosted page. Quick-tunnel hostnames are temporary: never commit them, and remove the environment values when the tunnels stop.

Safe lifecycle diagnostics are available at authenticated `GET /api/v1/dev/fake-payments/{payment_id}/diagnostics` in development only, alongside the existing payment status and platform refund/status views. The diagnostic response exposes status, purpose, safe provider references, operation types/statuses, and equipment command types/statuses—never credentials or cardholder data. The whole development router is omitted in production.
