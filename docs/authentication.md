# Authentication

Customers can authenticate by either verified phone OTP or username/password. Both methods issue
the same access/refresh JWT pair and use the existing refresh rotation, Redis JTI revocation, logout,
and client 401-recovery path.

## Phone login

`POST /api/v1/auth/request-code` and `POST /api/v1/auth/verify-code` now authenticate an existing
active user; they no longer create an account. OTP challenges have a five-minute TTL, single-use
consumption, five-attempt limit, resend cooldown, and per-target hourly request limit. Redis keys use
digests rather than phone or email values. Delivery goes through the provider-neutral `SmsRouter`;
auth code does not select A1, MTS, or life:) and does not infer carrier from a prefix. See
[`sms-delivery.md`](sms-delivery.md) for production configuration and operational safeguards.

## Password login and recovery

`POST /api/v1/auth/login/password` accepts `login` (username) and `password`. It uses lowercase
username lookup, a dummy Argon2id check for unknown accounts, a generic failure message, and
temporary IP-plus-username throttling. Email login is intentionally not enabled.

Recovery request responses are generic. A verified email is preferred, with verified phone as a
fallback. Verification returns a short-lived, single-use reset proof. Completing recovery stores a
new Argon2id hash and revokes prior sessions through the user session version.

Password policy is 12–128 characters with no composition rules. Paste and password-manager use are
supported by the Flutter fields.

## Configuration

- `BACKEND_SMS_PROVIDER=fake` provides deterministic, network-free development/test behavior with
  `BACKEND_AUTH_DEV_CODE`; neither the code nor the full phone is logged.
- `BACKEND_SMS_PROVIDER=smsby` selects the real SMS.BY adapter explicitly. It requires
  `BACKEND_SMSBY_API_KEY` and `BACKEND_SMSBY_ALPHANAME_ID`; the URLs and bounded timeouts are also
  configurable. Use `python -m scripts.test_sms_delivery --yes` only for a deliberate real-message
  smoke test.
- `BACKEND_SMS_PROVIDER=router` follows the primary/secondary/tertiary provider configuration.
  `smsby` is the documented production adapter currently implemented. No credentials are committed.
- Staging and production use of the fake provider is refused during startup and delivery.
- Fake development verification must not be enabled in production.
