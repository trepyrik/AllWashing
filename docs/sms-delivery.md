# Belarus SMS delivery

## Customer and number model

AllWashing accepts common Belarus mobile-number formatting and normalizes it to
`+375XXXXXXXXX` with `phonenumbers`. Non-Belarus and non-mobile destinations are rejected before
delivery. A customer never chooses A1, MTS, or life:); the same `SmsRouter.send_otp` path handles
every valid Belarus mobile number.

Number prefixes are **not** a routing authority. Mobile-number portability means a prefix cannot
reliably identify the current carrier. Provider priority is deployment configuration only. If
carrier-aware operations are ever required, use a contracted MNP lookup service rather than a
prefix table.

## Architecture and results

Auth creates one OTP challenge, stores only its keyed digest, and passes the challenge ID as the SMS
request ID. It renders the configurable short message template and calls `SmsRouter`. The router
invokes enabled providers sequentially in configured order, de-duplicates provider names, and stops
as soon as one provider accepts.

Each provider returns `SmsDeliveryResult` with provider, provider message ID, accepted flag,
provider-neutral status, retryability, sanitized error code, and error category. Categories are
`INVALID_DESTINATION`, `AUTHENTICATION_FAILED`, `RATE_LIMITED`, `PROVIDER_UNAVAILABLE`,
`TEMPORARY_NETWORK_ERROR`, `MESSAGE_REJECTED`, and `UNKNOWN`. Flutter receives only the generic
delivery failure; raw provider responses and provider names are not exposed.

Fallback occurs only for a failure explicitly classified as retryable. Invalid destinations,
authentication failures, message rejection, and ambiguous outcomes stop the chain. Calls are
bounded, sequential, and never simultaneous. A connect failure is safe to fall back from. A read
timeout is ambiguous because the provider may already have accepted the SMS, so the SMS.BY adapter
does not fall back in that case. This conservative rule prevents uncontrolled duplicate OTPs.

## Providers

### Fake

`fake` is deterministic, sends no network traffic, logs no OTP, and is forbidden in staging and
production. It is intended for local development and tests only.

### SMS.BY aggregator (implemented and recommended first launch)

The SMS.BY v2.5 documentation publishes:

- API documentation and API-key authentication: <https://app.sms.by/api/docs>
- single-message `POST /api/v1/sendQuickSMS` and delivery-status `GET /api/v1/checkSMS` contracts
  are documented there.

SMS.BY states that it works directly with mobile operators and supports sending internationally. Its
business page explicitly describes one-time codes as a transaction-confirmation use case. This
makes one aggregator account the simplest initial operator-independent deployment, subject to the
signed commercial terms actually guaranteeing the required A1, MTS, and life:) coverage.

Required external prerequisites are a legal-entity/business account, accepted commercial terms,
funded balance/tariff, API key, and a registered/approved alpha-name whose numeric ID is supplied to
AllWashing. Confirm coverage for all three Belarus networks in the executed contract and run
physical test deliveries before calling the deployment production-ready.

The adapter supports accepted-status normalization and polling final status as `ACCEPTED`,
`DELIVERED`, or `UNKNOWN`. The documented quick-send flow does not publish an idempotency-key field,
so ambiguous response timeouts are not retried. No delivery-receipt webhook endpoint is exposed:
the reviewed quick-send contract documents authenticated polling, while a secure callback signature
contract was not available. If a future provider supplies signed callbacks, authenticate them in a
provider-specific adapter before passing a normalized status to application code.

### Direct A1, MTS, and life:) boundaries

`a1`, `mts`, and `life` are reserved provider identifiers in the factory, but selecting one fails
closed. No request URL, authentication scheme, or response mapping is fabricated.

- **A1:** A1 advertises Smart-рассылка for business and API integration, but the reviewed public
  material did not provide a stable Belarus transactional API request/authentication contract.
  Obtain a business contract, API documentation/endpoint, credentials, approved sender name,
  transactional/OTP approval, coverage terms, delivery-receipt authentication, and test access from
  A1 before implementing the adapter.
- **MTS Belarus:** public MTS Belarus material reviewed did not establish a transactional A2P API
  contract suitable for this adapter. Russian MTS Маркетолог documentation is not authority for an
  MTS Belarus integration. Obtain the Belarus business contract, API documentation/endpoint,
  credentials, sender registration, OTP/template rules, cross-network coverage, receipt security,
  and test access.
- **life:) Belarus:** public material reviewed did not expose a sufficiently precise transactional
  API contract. Obtain a life:) business contract, API documentation/endpoint, credentials,
  approved sender, OTP/template rules, cross-network coverage, receipt security, and test access.

Operator business products may deliver beyond their own subscribers, but AllWashing must rely on
the contracted coverage rather than an operator name or number prefix.

## Configuration

Local/test:

```dotenv
BACKEND_SMS_PROVIDER=fake
BACKEND_AUTH_DEV_CODE=000000
```

Production aggregator:

```dotenv
BACKEND_SMS_PROVIDER=smsby
BACKEND_SMS_SECONDARY_PROVIDER=
BACKEND_SMS_TERTIARY_PROVIDER=
BACKEND_SMS_DISABLED_PROVIDERS=
BACKEND_SMS_HTTP_TIMEOUT_SECONDS=10
BACKEND_SMS_CONNECT_TIMEOUT_SECONDS=3
BACKEND_SMSBY_API_URL=https://app.sms.by/api/v1/sendQuickSMS
BACKEND_SMSBY_STATUS_API_URL=https://app.sms.by/api/v1/checkSMS
BACKEND_SMSBY_API_KEY=<secret from provider>
BACKEND_SMSBY_ALPHANAME_ID=<approved numeric sender ID>
BACKEND_SMS_MESSAGE_TEMPLATE=Код AllWashing: {code}. Никому не сообщайте его.
```

`router` remains available for explicitly configured ordered providers and safe fallback. Provider
names may be disabled with a comma-separated list. Secrets belong in the deployment secret store,
never source control. Keep the API URLs HTTPS. Startup fails closed when `smsby` credentials or
alpha-name ID are missing, and fake delivery is rejected in staging and production.

## Security and observability

Transport changes do not alter the five-minute OTP TTL, keyed OTP digest storage, single-use
consumption, five-attempt maximum, resend cooldown, hourly target limit, or enumeration-resistant
password-reset response. The SMS contains no password or profile data.

Safe structured delivery logs contain the challenge/request ID, provider, a truncated SHA-256 phone
hash, provider message ID, normalized status, accepted flag, and retry/fallback classification. They
never contain the OTP, full phone, API key, authorization header, message text, or raw provider
response. Support tooling may use these safe fields; customer UI must not display provider details.

## Acceptance testing

Automated tests cover provider order, acceptance, retryable fallback, definitive rejection, total
unavailability, disabled and duplicate providers, deterministic fake delivery, common Belarus
formats, SMS.BY response/error normalization, conservative timeout behavior, status polling, and all
auth OTP paths.

Real acceptance requires credentials injected outside source control and a manually supplied test
number. The controlled smoke command is intentionally separate from pytest and browser E2E:

```text
python -m scripts.test_sms_delivery --phone +375... --yes
# or set SMS_TEST_PHONE and use: python -m scripts.test_sms_delivery --yes
```

It reads `BACKEND_SMSBY_API_KEY`, `BACKEND_SMSBY_ALPHANAME_ID`, and provider URLs from the
environment, masks the destination, and polls `checkSMS` without printing secrets. Do not run it
unless sending a real, potentially billable SMS is intended. If those credentials or a test phone
are unavailable, the result is `REAL SMS TEST = NOT RUN`.

Record provider acceptance, physical receipt, and successful OTP verification. Repeat on A1, MTS,
and life:) test SIMs when available. Do not infer or claim multi-network delivery from a prefix or
from an unexecuted contract.
