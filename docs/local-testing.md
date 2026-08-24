# Local development and payment verification

These instructions are for local development. They do not establish production readiness,
PCI DSS compliance, or real-card acceptance.

## Start the complete local stack

From the repository root in PowerShell:

```powershell
docker compose config
docker compose --profile gateway up --build -d postgres redis backend web wash-gateway
docker compose --profile gateway ps
```

The local services are:

- backend: `http://127.0.0.1:8000`
- Swagger: `http://127.0.0.1:8000/docs`
- web: `http://127.0.0.1:8080`

Check them with:

```powershell
curl.exe http://127.0.0.1:8000/health
curl.exe http://127.0.0.1:8000/ready
curl.exe -I http://127.0.0.1:8080
docker compose logs backend web --tail 100
docker compose --profile gateway logs wash-gateway --tail 100
```

Do not run `docker compose down -v` when development data must be preserved. The `-v`
option deletes the PostgreSQL and Redis volumes.

## Development database versus test database

The running backend uses the persistent `allwashing` development database. Pytest uses the
separate `allwashing_test` database configured by `BACKEND_TEST_DATABASE_URL`.

At pytest session startup, the test harness:

1. requires `BACKEND_TEST_DATABASE_URL`;
2. requires `BACKEND_TEST_DATABASE_RESET_ALLOWED=true`;
3. rejects the development database and ambiguous/non-test database names;
4. drops and recreates only the guarded test database; and
5. applies the real Alembic migrations through `head`.

The Compose defaults already provide these test settings, so the normal safe command is:

```powershell
docker compose exec -T backend pytest -q
```

That command also recreates the test database. It is the preferred way to reset test state.
If a manual reset is necessary, use the exact local test database name and never substitute
`allwashing`:

```powershell
docker compose exec -T postgres psql -U allwashing -d postgres -c "DROP DATABASE IF EXISTS allwashing_test WITH (FORCE);"
docker compose exec -T postgres psql -U allwashing -d postgres -c "CREATE DATABASE allwashing_test OWNER allwashing;"
docker compose exec -T -e APP_ENV=test -e BACKEND_DATABASE_URL=postgresql+asyncpg://allwashing:change-me@postgres:5432/allwashing_test backend alembic upgrade head
```

Run backend verification with:

```powershell
docker compose exec -T backend ruff check .
docker compose exec -T backend ruff format --check .
docker compose exec -T backend mypy app
docker compose exec -T backend pytest -q
docker compose exec -T backend pytest -q
docker compose exec -T backend pytest -q -m payment_security
```

## Vue web checks

The lockfile-backed checks are:

```powershell
cd apps/web
npm.cmd ci
npm.cmd test
npm.cmd run build
npm.cmd audit --audit-level=high
```

The Docker production build receives `VITE_API_BASE_URL=http://localhost:8000`. Verify the
runtime through `http://127.0.0.1:8080` and check that the JS and CSS assets return HTTP 200.

## Flutter checks and local runtime

With the portable SDK installed at `D:\dev\flutter`, configure the current PowerShell process:

```powershell
$env:Path = 'D:\dev\flutter\bin;' + $env:Path
cd apps/mobile
flutter doctor -v
flutter pub get
flutter analyze
flutter test
flutter build web --dart-define=API_BASE_URL=http://127.0.0.1:8000
flutter build apk --debug --dart-define=API_BASE_URL=http://10.0.2.2:8000
```

Chrome is the verified local runtime target:

```powershell
flutter run -d chrome --dart-define=API_BASE_URL=http://127.0.0.1:8000
```

Use `q` to terminate it cleanly. Android emulators reach the host backend at `10.0.2.2`.
Windows-native builds additionally require Visual Studio with the **Desktop development with
C++** workload. iOS builds require macOS and Xcode and are not claimed by this Windows setup.
The generated Android application ID remains Flutter's `com.example.all_washing_mobile`
development placeholder; choose the real production ID through the product release process.

## Deterministic fake payment acceptance

The following isolated tests cover the payment and top-up acceptance matrix without external
provider credentials:

```powershell
docker compose exec -T backend pytest -q tests/integration/test_payment_flow.py tests/integration/test_wash_session_topups.py -k "fake_equipment_to_settlement_end_to_end or retryable_and_unknown_equipment_results_do_not_guess_settlement or equipment_to_reconciliation_recovery_end_to_end or refund_worker_success_uses_capture_uid_and_finalizes_refunded or refund_response_loss_recovers_by_get_without_second_post or success_applies_credit_once_then_captures_and_settles or definitive_non_execution_voids_without_credit or unknown_equipment_is_manual_review_without_credit_capture_void_or_retry"
```

This verifies successful authorization/equipment/CAPTURE to `PAID`, definitive equipment
failure/VOID to `CANCELLED`, unknown equipment to `MANUAL_REVIEW`, GET-only CAPTURE recovery,
full refund and refund response-loss recovery, and the corresponding top-up success/failure/
unknown outcomes. The complete fake demo can also be run against the isolated database only:

```powershell
docker compose exec -T -e APP_ENV=test -e BACKEND_DATABASE_URL=postgresql+asyncpg://allwashing:change-me@postgres:5432/allwashing_test backend python -m scripts.demo_payment_flow
```

Never run unscoped equipment or financial workers against a development queue known to contain
stale commands. For CLI checks, seed clean test fixtures and pass the same explicit test database
environment to `scripts.process_equipment_outbox`, `scripts.process_payment_settlement_outbox`,
and `scripts.process_payment_reconciliation`.

## Real bePaid sandbox boundary

A real sandbox attempt requires all of the following on the backend: sandbox Shop ID, sandbox
Secret Key, webhook public verification key, a publicly reachable HTTPS webhook URL, and a
public HTTPS return URL. Check only whether each setting is present; never print its value.
AllWashing must open bePaid's hosted checkout. Do not add raw card fields or automate entry of
PAN, CVV/CVC, or expiry data in repository code.
# Integrated local start

Start the persistent services, backend, admin web, and optional equipment gateway without deleting volumes:

```powershell
docker compose up -d --build
docker compose --profile gateway up -d wash-gateway
```

Run the customer web client separately:

```powershell
cd apps/mobile
flutter run -d chrome --web-port 8081 --dart-define API_BASE_URL=http://127.0.0.1:8000
```

Local URLs:

- Backend: `http://127.0.0.1:8000`
- Swagger/OpenAPI: `http://127.0.0.1:8000/docs`
- Owner/admin Vue: `http://127.0.0.1:8080`
- Customer Flutter Web: `http://127.0.0.1:8081`

The default development OTP is controlled by `BACKEND_AUTH_DEV_CODE` (Docker Compose defaults to `000000`). The explicit demo seed creates the fictional platform-admin phone `+375291111111` only when that phone does not already exist; it never changes an existing user's role. The customer app accepts CLIENT users.

Demo data is never automatic. To add the fictional map/subscription examples explicitly:

```powershell
docker compose exec -T backend python -m scripts.seed_demo
```

After seeding, the fake-provider acceptance flows can be exercised without card data:

```powershell
docker compose exec -T backend python -m scripts.demo_payment_flow
docker compose exec -T backend python -m scripts.demo_subscription_flow
```
