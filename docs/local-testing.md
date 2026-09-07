# Local acceptance environment

## Start

From the repository root on Windows, run:

```powershell
.\run-local.cmd
```

The default command is the release-confidence path. It builds the backend, Vue admin,
gateway, development worker, and current Flutter customer source; runs the backend suite
twice against `allwashing_test`; runs the explicit acceptance selection and static checks;
then starts and probes the complete local stack.

The command also runs the complete customer journey in Chrome or Edge. It does not print
`READY FOR MANUAL ACCEPTANCE` unless that real-browser test passes.

For later restarts, `--quick` skips the full backend, gateway, Flutter analysis, and Flutter
test suites. It still resolves the locked Flutter dependencies offline, creates a fresh Web
release build from current source, verifies that build with a one-time fingerprint, runs
migrations and the additive seed, and performs runtime smoke checks.

```powershell
.\run-local.cmd --quick
```

Use `--open-browser` only when you want the customer site opened after every check passes.

## Services

| Service | URL / role |
| --- | --- |
| Backend | http://127.0.0.1:8000 |
| Swagger | http://127.0.0.1:8000/docs |
| Customer Flutter Web | http://127.0.0.1:9191 |
| Vue admin | http://127.0.0.1:8080 |
| Development acceptance dashboard | http://127.0.0.1:8080/local-acceptance |
| PostgreSQL | development and isolated `allwashing_test` databases |
| Redis | application state and expiring auth challenges |
| Development worker | fake equipment, capture/void, and reconciliation progression |
| Wash gateway | local gateway scaffold |

The acceptance command always uses `.env.example` and refuses any configuration that is not
`APP_ENV=development` with fake SMS, email, payment, and equipment providers. Diagnostics are
explicitly enabled only for this development workflow. Normal Compose defaults keep them off.

## Flutter and Device Guard

Host Dart is not used. Device Guard is not disabled, bypassed, or reconfigured.

Flutter runs in a digest-pinned `plugfox/flutter:3.47.1-web` toolchain image whose embedded
official Flutter repository revision is checked against
`6655482ec06e547f90abf8ae7590466f4415978d`. The public pub.dev storage API is blocked in the
current host environment, so the container mounts `%LOCALAPPDATA%\Pub\Cache` and resolves the
committed `pubspec.lock` with `--offline --enforce-lockfile`. No SDK or dependency cache is
committed or copied into the final Nginx image.

## Development verification codes

After a fake SMS or email request, the local Flutter build asks:

```text
GET /api/v1/dev/auth/challenges/{challenge_id}
```

and displays `DEV code: ...`. The endpoint exists only when the backend is in development,
the explicit diagnostics flag is enabled, the matching provider is fake, and the configured
code matches the challenge digest. It returns only the six-digit code and remaining lifetime.
It returns 404 for unknown, expired, consumed, disabled, or real-provider challenges. Enabling
diagnostics in staging or production prevents backend settings from loading.

## Stop and logs

```powershell
.\logs-local.cmd
.\stop-local.cmd
```

Stopping never removes volumes. Do not use `docker compose down -v`; the normal development
database is intentionally preserved.

## Automated acceptance selection

The runner invokes `scripts/test-local-acceptance.ps1`. It covers registration, both login
modes, refresh/logout/reset, FREE and paid subscriptions, nearby/map access, reservation,
fake wash payment settlement, fake top-up settlement, OTP and email-proof single use, no raw
card inputs, test-database isolation, and development CORS. All backend test invocations are
configured to drop and recreate only the database whose name ends in `_test`.

After the stack starts, the browser E2E uses the compiled Flutter site and the real local backend.
It creates a unique customer, verifies phone and email through development diagnostics, confirms
FREE/PLUS/MAX, purchases PLUS, reserves an available deterministic PLUS wash, completes fake
payment, verifies the active wash session, exercises password reset and both login modes, and
checks reload persistence. The additive seed provides exactly six canonical acceptance washes:
two each for FREE, PLUS, and MAX access, without deleting other development data.

## Common failures

- `Docker Desktop is not running`: start Docker Desktop, then rerun the command.
- `Local Dart package cache not found`: run a previously approved Flutter dependency restore
  once so `%LOCALAPPDATA%\Pub\Cache` contains the locked packages. Do not weaken Device Guard.
- `version solving failed` in offline mode: the committed lockfile references a package absent
  from the host cache; restore that package when pub.dev storage is reachable, then rerun.
- Port 8000, 8080, or 9191 is busy: stop the conflicting program or the previous AllWashing
  stack with `.\stop-local.cmd`.
- A health check fails: inspect `.\logs-local.cmd`; the runner deliberately does not print READY.
- Fake checkout returns JSON: authorization succeeded. Return to the customer tab; polling and
  the local worker advance the durable equipment/payment state.
