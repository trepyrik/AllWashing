# Roadmap

## Sprint 0 - выполнено в bootstrap

- Монорепозиторий.
- Docker Compose.
- Backend foundation.
- Vue shell.
- Flutter shell.
- Gateway local idempotency journal.
- CI.

## Sprint 1 - Identity and tenancy

- Production SMS adapter.
- Refresh-token rotation and revocation.
- Company/role onboarding.
- Owner invitations.
- Audit log persistence.

## Sprint 2 - Wash catalog and geography

- CRUD компаний, моек, постов и услуг.
- Версии тарифов.
- PostGIS geography column + GIST index.
- `ST_DWithin` nearby query.
- Owner forms and moderation.
- Yandex MapKit mobile PoC.

## Sprint 3 - QR and checkout

- Public QR token.
- Station reservation.
- Checkout snapshot with tariff version.
- QR scanner mobile flow.

## Sprint 4 - Payments

- Payment provider sandbox adapter.
- Raw webhook event journal.
- Idempotency and state machine.
- Authorization/capture/void/refund flows.
- Receipt integration contract.

## Sprint 5 - Equipment pilot

- Identify controller vendor/model/protocol.
- Implement one adapter.
- Command signing and expiry.
- Local offline queue.
- Duplicate-start prevention.

## Sprint 6 - Pilot readiness

- History, support, push.
- Basic owner analytics.
- Security review.
- Load/smoke/E2E tests.
- TestFlight / Google Play closed testing.

## Implemented in Sprint 2 foundation

- Company and company-user domain entities.
- Owner APIs for companies, washes, stations, QR issuance, and tariff publication.
- Versioned per-program tariffs stored in minor BYN units per minute.
- Station QR resolution endpoint with wash, station, and current tariff snapshot.
- Exact millisecond billing accumulator that preserves fractional kopecks.
- Migration `0002` and enriched Minsk demo seed.

## Next implementation block

- Station reservations with expiration and row locking.
- Fake and production payment-provider adapters.
- Payment state machine, idempotency ledger, and webhook inbox.
- Wash sessions and equipment command outbox.
