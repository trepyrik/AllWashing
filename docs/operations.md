# Operations runbook

## Backup

Provide `BACKEND_DATABASE_URL` through the deployment environment and keep `pg_dump` available:

```powershell
.\scripts\backup-postgres.ps1 -OutputDirectory .\backups
```

The script creates a timestamped custom-format dump, checks that it is non-empty, never prints the
database password, and does not modify the source database. Keep backups in encrypted external
storage. A practical starting policy is daily backups, a short local recovery window, and a
longer retention period defined by the operator and applicable privacy policy.

## Restore validation

Always restore to a new, explicitly named database first:

```powershell
.\scripts\restore-postgres.ps1 -BackupFile .\backups\allwashing-20260916-120000.dump `
  -TargetDatabase allwashing_restore_20260916
```

The restore script refuses to use the source database and refuses an existing target unless
`-AllowExistingTarget` is explicitly supplied. After restore, run `alembic upgrade head` against
the validation database and query basic counts before considering the backup valid. Never use the
normal production URL as an implicit target.

## Monitoring and alerts

Export or collect structured JSON logs with `request_id`, environment, route, status, and duration.
Recommended alerts are sustained HTTP 5xx, readiness failures, database pool exhaustion, Redis
unavailability, stuck `AUTHORIZED` or `MANUAL_REVIEW` payments, `UNKNOWN` equipment outcomes,
offline stations, worker backlog, disk pressure, and backup failures. The application exposes
lightweight health/readiness hooks but does not require a paid monitoring service.

## Proxy and forwarded headers

Only the explicitly configured proxy addresses may supply the client IP through
`X-Forwarded-For`. Keep `BACKEND_TRUSTED_PROXY_IPS` limited to the private proxy address/range
actually used by the deployment. The proxy terminates HTTPS, forwards a request ID, and applies
security headers; do not expose the internal service ports directly.
