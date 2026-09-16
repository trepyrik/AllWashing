# AllWashing staging

This is a production-like staging architecture, not a production deployment. The canonical
stack is `docker-compose.staging.yml`; it requires a deployment-only `.env.staging` copied from
`.env.staging.example`. The populated file, certificates, database dumps, and registry tokens
must stay outside Git.

## Architecture

The reverse proxy is the only public entrypoint. It routes configurable HTTPS hosts to the
customer Flutter Web app, the Vue owner/admin portal, and FastAPI. The proxy also redirects HTTP
to HTTPS, applies security headers, limits request bodies, and forwards request IDs and proxy
headers.

PostgreSQL and Redis use persistent named volumes and an internal data network. Backend, worker,
frontends, and the wash gateway use an internal private network; PostgreSQL/Redis have no host
ports. The staging gateway is isolated and runs the `FakeController` adapter by explicit policy,
so it cannot control real hardware.

Minimum host requirements are a Linux host with Docker Engine and the Compose plugin, enough disk
for the PostgreSQL volume and retained backups, sufficient memory for the listed services, and
outbound HTTPS/DNS for image pulls and optional OSM/OSRM, bePaid sandbox, email, or SMS providers.

Expected firewall exposure is TCP 80/443 only. Keep 5432, 6379, gateway control ports, worker
processes, and metrics private.

## Environment and provider policy

`APP_ENV=staging` is validated at startup. DEV authentication diagnostics and the development
challenge endpoint are not mounted, so no DEV OTP is exposed. CORS must be an explicit list of
HTTPS non-local origins; wildcard and localhost origins are rejected.

The example intentionally uses an explicit, visible non-production policy while external
credentials are unavailable:

- SMS: `fake` only because `BACKEND_STAGING_ALLOW_FAKE_SMS=true`; this is not real SMS and has no
  public code retrieval mechanism. Use a secret-backed staging fixture/account for auth smoke.
- Email: `fake` only because `BACKEND_STAGING_ALLOW_FAKE_EMAIL=true`.
- Payment: `fake` only because `BACKEND_STAGING_NON_PAYMENT_ACCEPTANCE=true`; this environment is
  `NON-PAYMENT-ACCEPTED` and must not be used to claim bePaid acceptance.
- Equipment: backend uses the authenticated gateway service, whose controller is explicitly fake.

There is no silent fallback. To activate real staging providers, replace the explicit flags and
configure credentials: SMS.BY, SMTP, bePaid sandbox, and a real gateway/controller as appropriate.
Production still rejects fake providers and staging non-payment mode.

## Secrets and callbacks

Required values are supplied by the server environment, CI secret store, or deployment secret
manager: database/Redis passwords, application secret, metrics token, gateway token, and any real
provider credentials. Redis supports an authenticated `redis://` URL for the private Compose
service and `rediss://` for managed TLS Redis. Remote PostgreSQL TLS parameters can be included in
`BACKEND_DATABASE_URL` when the managed service requires them.

Use HTTPS callback URLs for payment return and webhook endpoints. Replace the example staging
hostnames with real DNS names in `.env.staging`; no localhost callback is valid in staging.

## Images and build metadata

Images are tagged with the exact 40-character Git SHA, never only `latest`:

```text
ghcr.io/trepyrik/allwashing-backend:<sha>
ghcr.io/trepyrik/allwashing-web:<sha>
ghcr.io/trepyrik/allwashing-mobile-web:<sha>
ghcr.io/trepyrik/allwashing-gateway:<sha>
```

The backend `/version` endpoint returns only service, environment, release version, and Git SHA.
The staging Dockerfiles install runtime dependencies only and run as non-root users where
practical. The frontend images contain built static assets, not development servers or secrets.

## Initial setup and deployment

1. Install Docker Engine/Compose on a Linux staging host and create `/opt/allwashing` plus a
   separate backup directory.
2. Install DNS records for the customer, admin, and API hosts. Obtain certificates through the
   operator's ACME/certificate process and place `fullchain.pem` and `privkey.pem` in the path set
   by `TLS_CERTIFICATE_DIR`.
3. Copy `.env.staging.example` to `.env.staging`, replace every placeholder, and set `IMAGE_TAG`,
   `APP_VERSION`, and `GIT_SHA` to the same release SHA.
4. Pull immutable images and run:

   ```bash
   ./scripts/deploy-staging.sh
   ```

   The script checks `APP_ENV=staging` and a SHA-only image tag, starts private data services,
   creates a non-empty custom-format PostgreSQL backup, runs one migration job, starts the app,
   waits for service health, and executes the public smoke test when its URLs are set.

The migration job is deliberately separate from backend replicas:

```text
backup -> migration job -> application rollout -> /health and /ready -> smoke test
```

If migration fails, the application rollout does not proceed and the database is not destroyed.
Do not run `alembic downgrade` automatically.

## Backup and restore

`STAGING_BACKUP_DIR` controls backup storage and defaults to `/var/backups/allwashing`. Retain
backups according to the operator's privacy and recovery policy, preferably in encrypted external
storage. The deploy script verifies the dump is non-empty before migration.

To validate a backup without overwriting staging, use the restore runbook. On Linux staging hosts:

```bash
./scripts/restore-postgres.sh /var/backups/allwashing/staging.dump \
  allwashing_restore_20260916
```

On Windows development hosts, the existing PowerShell variant is also available:

```powershell
.\scripts\restore-postgres.ps1 -BackupFile .\backups\staging.dump `
  -TargetDatabase allwashing_restore_20260916
```

The target database must be new and different from the source. Run migrations and basic row-count
checks against that validation database; never point restore at the active staging database.

## Health, smoke, logging, and monitoring

- `/health` is liveness and includes non-sensitive environment/version metadata.
- `/ready` checks configuration, PostgreSQL, Redis, and Alembic state. It does not depend on
  optional OSM/OSRM/SMS availability.
- `/version` records the immutable release identity.
- `/metrics` is internal-only in staging/production and requires `X-Metrics-Token`; the backend
  private network prevents public access. It exposes request totals, status classes, latency sum,
  and process uptime. Structured stdout logs include request ID, route, status, and duration.

Run smoke checks with:

```bash
STAGING_API_URL=https://api.staging.example.com \
STAGING_CUSTOMER_URL=https://customer.staging.example.com \
STAGING_ADMIN_URL=https://admin.staging.example.com \
./scripts/staging-smoke.sh
```

Alert on readiness failure, sustained 5xx/high latency, PostgreSQL or Redis errors, gateway/offline
stations, `UNKNOWN` equipment outcomes, payment `MANUAL_REVIEW`, worker backlog, backup failure,
and disk pressure. Docker stdout/stderr is intentionally structured for collection by any later
central logging platform; no paid vendor is required.

## CI/CD

`.github/workflows/ci.yml` gates backend tests, Ruff, format, MyPy, fresh PostGIS migrations,
Flutter analyze/tests/Web build, Vue tests/typecheck/build, gateway tests, Bandit, pip-audit, and
gitleaks. No real provider credentials are required. The fresh migration job uses an isolated
PostGIS service database and Redis service.

`.github/workflows/staging-images.yml` is manually dispatchable and builds SHA-tagged backend,
web, mobile, and gateway images. Registry login uses GitHub secrets; if registry credentials are
not configured, no registry success is claimed.

`.github/workflows/staging-deploy.yml` is manually dispatchable, uses protected staging secrets and
SSH keys supplied by GitHub, has concurrency locking, and runs the remote backup/migration/readiness/
smoke sequence. It never deploys on arbitrary feature-branch pushes.

## Rollback and limitations

For an application rollback, redeploy the previous known-good SHA without changing the database:

```bash
./scripts/rollback-staging.sh <previous-40-char-sha>
```

Schema rollback is not automatic. Prefer a forward-compatible fix. If a reviewed restore is
required, restore into a separate validation database first and follow the incident/runbook
approval process. Minimal-downtime behavior is not claimed; this is a safe staged rollout with
health gates.

REAL STAGING DEPLOY = NOT RUN unless an actual host, DNS, certificate, registry, and secret store
are provided. REAL HTTPS CERTIFICATE = NOT RUN in this repository-only validation. Real payment,
SMS, carrier, and hardware acceptance are also external gates.

Local development remains unchanged: `run-local.cmd`, `run-local.cmd --quick`, `stop-local.cmd`,
and `logs-local.cmd` continue using fake SMS/email/payment and `FakeController`.
