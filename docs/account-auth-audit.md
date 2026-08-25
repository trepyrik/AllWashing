# Account and authentication audit

This audit records the state at commit `742a466` before the customer-account work.

## Existing user domain

`app.modules.users.models.User` was the only identity model. It contained `id`, a unique indexed
`phone`, `role`, `is_active`, `bonus_balance_minor`, and `created_at`. The phone-login service
normalized accepted numbers to E.164 with `phonenumbers` before lookup or creation. There were no
duplicate User/Profile/Auth database models.

The only profile API was `GET /api/v1/users/me`; its response contained `id`, `phone`, `role`, and
`is_active`. There was no profile editing API, first/last name, avatar, verification state, email,
username, password hash, or account session version.

## Existing OTP and token behavior

- `POST /api/v1/auth/request-code` generated a six-digit phone OTP, stored a secret-key-bound SHA-256
  digest in Redis for 300 seconds, and used `BACKEND_AUTH_DEV_CODE` outside production.
- `POST /api/v1/auth/verify-code` consumed the OTP and used `get_or_create_user`, so phone OTP was
  both sign-in and implicit account creation.
- `POST /api/v1/auth/refresh` rotated a JWT refresh token by placing its JTI in Redis until expiry
  and issuing a new access/refresh pair.
- `POST /api/v1/auth/logout` revoked the presented access token and optional refresh token.
- Access JWTs lasted 15 minutes by default and refresh JWTs 30 days. Both were HS256 signed using
  the application secret and carried `sub`, `type`, `iat`, `exp`, and `jti`.
- API dependencies checked token type, JTI revocation, user existence, and `is_active`.

The original OTP flow had no resend cooldown, attempt counter, per-target request limit, SMS
adapter, or production delivery implementation. Development printed OTP values. This branch
replaces that behavior; codes are no longer logged.

## Missing account capabilities

There was no password support, password login/recovery/change, username support, email support,
email delivery, registration session, phone/email change flow, or independent verification proof.

## Payment-account and card support

The backend already had tenant-scoped `PaymentProviderAccount` rows with credential references,
environment matching, routing, and bePaid sandbox credential resolution. Card entry occurred only
on the hosted provider checkout. The payment APIs and Flutter received only a provider-hosted
`checkout_url`.

There was no customer payment-method model, token vault, card-on-file request, provider token
parsing, default card, or unlink API. Existing repository documentation explicitly listed saved
cards/tokenization as out of scope. No existing table or API accepted PAN, CVV, or a provider card
token from a frontend.

## Database baseline

Migrations `0001` through `0013` defined the single users table plus companies, washes, tariffs,
reservations, payment accounts, settlement/refund/top-up state, and subscriptions. The account
extension therefore belongs in an additive migration after `0013`; existing users and development
data must not be recreated.
