# AllWashing / WashGo

## One-command local acceptance

On Windows, run `.\run-local.cmd` from the repository root. Use `.\run-local.cmd --quick` for a
later restart, `.\logs-local.cmd` for service logs, and `.\stop-local.cmd` to stop services without
removing data. See [local testing](docs/local-testing.md) and
[manual registration](docs/manual-registration.md).

READY is printed only after the compiled Flutter customer application completes the real-browser
registration, login, subscription, reservation, and fake-payment journey. Then open the customer
at http://localhost:9191. A development-only status dashboard is available at
http://localhost:8080/local-acceptance. Local SMS, email, payment, and equipment providers are
explicitly fake; real providers require their own credentials and are not claimed by this check.

## Sprint 3 fake payment flow

Sprint 3 adds PostgreSQL-backed station reservations, an explicit payment state machine,
an idempotent webhook inbox, wash sessions, and a transactional equipment-command outbox.
The fake payment and equipment providers are development/test adapters only; application
configuration rejects the fake payment provider in production.

```powershell
docker compose up --build -d
docker compose exec backend alembic upgrade head
docker compose exec backend python -m scripts.seed_demo
docker compose exec backend python -m scripts.demo_payment_flow
docker compose exec backend python -m scripts.process_equipment_outbox
docker compose exec backend pytest
```

The authenticated mobile flow starts with `GET /api/v1/qr/{token}`, then calls
`POST /api/v1/stations/{station_id}/reservations` and `POST /api/v1/payments` with an
`Idempotency-Key` header. In development, authorize through
`POST /api/v1/dev/fake-payments/{payment_id}/authorize`.

See [`docs/sprint-3-payment-flow.md`](docs/sprint-3-payment-flow.md) for architecture,
failure paths, API examples, configuration, and limitations.

Монорепозиторий MVP SaaS-платформы для автомоек самообслуживания и обычных автомоек.

## Что уже подготовлено

- FastAPI backend с `/health`, `/ready`, passwordless OTP-аутентификацией для dev, JWT access/refresh токенами и базовыми API пользователей/моек.
- PostgreSQL + PostGIS и Redis в Docker Compose.
- Vue 3 + TypeScript кабинет владельца/администратора с проверкой backend.
- Flutter-заготовка клиентского приложения с feature-first структурой.
- Python gateway-заготовка с локальным SQLite-журналом идемпотентных команд.
- Alembic migration, demo seed, тесты, GitHub Actions CI.
- Исходные технические задания в `docs/specification/`.

Это фундамент первых спринтов, а не завершённый коммерческий MVP. Платежи, Yandex MapKit, реальные SMS, фискализация и подключение контроллера конкретной мойки требуют внешних ключей и документации оборудования.

## Архитектура

```text
Flutter iOS/Android ─┐
                     ├─ HTTPS ─> FastAPI ─> PostgreSQL/PostGIS
Vue owner/admin ─────┘                  ├─> Redis / Celery
                                        ├─> payment provider
                                        └─> wash gateway ─> controller
```

## Быстрый запуск через Docker

### Windows PowerShell

```powershell
Copy-Item .env.example .env
docker compose up --build -d
curl.exe http://127.0.0.1:8000/health
curl.exe http://127.0.0.1:8000/ready
Start-Process http://127.0.0.1:8080
```

### Linux/macOS

```bash
cp .env.example .env
docker compose up --build -d
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/ready
```

## Dev OTP

В development окружении код входа задаётся переменной:

```text
BACKEND_AUTH_DEV_CODE=000000
```

Этот режим запрещено использовать в production.

## Основные команды

```bash
# Логи
docker compose logs -f backend

# Миграции
docker compose exec backend alembic upgrade head

# Демо-данные Минска
docker compose exec backend python -m scripts.seed_demo

# Backend tests
docker compose exec backend pytest

# Остановить
docker compose down
```

## Структура

```text
apps/backend       FastAPI modular monolith
apps/web           Vue owner/admin SPA
apps/mobile        Flutter client scaffold
services/wash-gateway  local equipment gateway
infrastructure     nginx/monitoring placeholders
docs               architecture, roadmap, original specifications
```

## Следующий безопасный порядок работ

1. Поднять инфраструктуру и пройти smoke tests.
2. Подключить реального SMS-провайдера.
3. Реализовать owner CRUD для компаний, моек, постов и тарифов.
4. Добавить Yandex MapKit и PostGIS `ST_DWithin` поиск.
5. Сделать QR public token flow.
6. Подключить sandbox платёжного провайдера и state machine.
7. Получить модель контроллера пилотной мойки и реализовать один equipment adapter.

Подробности: `docs/ROADMAP.md` и `docs/ARCHITECTURE.md`.
