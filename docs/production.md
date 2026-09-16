# Staging and production deployment

This repository contains a production-like Compose definition, but it is not a production
deployment by itself. Copy `.env.production.example` into a deployment-only secret store and
replace every placeholder. The checked-in example is intentionally `APP_ENV=staging` and uses
the private Compose PostgreSQL/Redis services; a real production environment must use `APP_ENV=production`,
production payment mode, and TLS-authenticated Redis (`rediss://`) or an equivalent managed service.
Never commit the resulting file or certificates.

For the separate staging rollout, use [`docs/staging.md`](staging.md),
`.env.staging.example`, and `docker-compose.staging.yml`. This production-like stack adds the
private gateway/data networks, configurable HTTPS proxy template, immutable SHA images, and the
single migration job used by staging.

## Environment policy

`APP_ENV=development` is the only environment that permits fake SMS, email, payment, equipment,
and explicit DEV diagnostics. `APP_ENV=test` uses isolated deterministic fakes. Staging and
production require explicit non-fake providers, non-local database/Redis URLs, explicit HTTPS
origins and public URLs, and a non-placeholder application secret. Production additionally
requires `rediss://` for Redis and production payment mode.

The application validates these invariants before serving requests. Invalid staging/production
configuration fails closed; it does not silently downgrade to a fake provider. `/health` is a
liveness check. `/ready` checks configuration, the database, Redis, and the applied Alembic
version, without contacting optional SMS or catalog providers.

## Deployment flow

1. Build and tag backend, Vue, and Flutter Web images with the commit SHA; do not deploy `latest`.
2. Create and verify a database backup.
3. Run exactly one migration job:

   ```powershell
   docker compose --env-file .env.production -f docker-compose.production.yml run --rm migration
   ```

4. Start the services:

   ```powershell
   docker compose --env-file .env.production -f docker-compose.production.yml up -d
   docker compose --env-file .env.production -f docker-compose.production.yml ps
   ```

5. Verify `/health`, `/ready`, the customer host, the admin host, and the API smoke flow.
6. Monitor 5xx rate, readiness, database/Redis errors, payment backlog, equipment status, and
   worker logs before declaring the deployment accepted.

The reverse proxy is the only public entrypoint. PostgreSQL, Redis, backend, worker, and frontend
containers are private. Install real ACME-managed certificates at the directory supplied by
`TLS_CERTIFICATE_DIR`; the checked-in Nginx file contains only example hostnames.

For production, the current bePaid adapter is sandbox-only and therefore fails closed. Production
payment requires an approved production-capable adapter before changing `APP_ENV=production`.

## Rollback

Roll application services back to the previous immutable image tag. Avoid automatic destructive
Alembic downgrades; use a forward fix or a reviewed restore into a separate validation database.
Stop the deployment only when readiness or error thresholds require it, and preserve logs and the
backup used for the release.

Real payment, SMS, equipment, certificate, firewall, and external staging acceptance remain
separate gates. This repository does not claim production readiness without those external tests.
