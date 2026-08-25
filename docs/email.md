# Email delivery and verification

Routes and services depend on the `EmailProvider` protocol rather than a vendor SDK. Implementations
are `fake` for deterministic development and `smtp` for real delivery. The fake adapter sends
nothing and logs no code; tests use `BACKEND_EMAIL_DEV_CODE` outside production.

Set `BACKEND_EMAIL_PROVIDER=smtp` and configure:

- `BACKEND_SMTP_HOST`
- `BACKEND_SMTP_PORT`
- `BACKEND_SMTP_USERNAME`
- `BACKEND_SMTP_PASSWORD`
- `BACKEND_SMTP_FROM_EMAIL`
- `BACKEND_SMTP_FROM_NAME`
- `BACKEND_SMTP_USE_TLS`

Credentials belong only in deployment secrets or an ignored local environment. Verification and
password-reset messages use minimal Russian AllWashing templates. The public account base URL is
`BACKEND_ACCOUNT_PUBLIC_BASE_URL`; non-development deployment links must be HTTPS.

Registration email proof is independent from phone proof. Authenticated email change verifies the
new address before atomically replacing the old one; the previous verified address stays active
until then and receives a security notification when delivery is configured.
