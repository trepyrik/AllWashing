# Архитектура MVP

## Решение

На MVP используется модульный монолит FastAPI. Это соответствует техническому заданию и снижает стоимость разработки/эксплуатации по сравнению с ранним переходом на микросервисы.

## Контуры

- **Mobile:** Flutter, Riverpod, go_router, Dio. Карта и QR будут добавлены отдельными вертикальными срезами.
- **Backend:** FastAPI, Pydantic 2, SQLAlchemy 2, Alembic, PostgreSQL/PostGIS, Redis.
- **Web:** Vue 3, TypeScript, Vite, Pinia, TanStack Query.
- **Gateway:** Python daemon + SQLite local journal + HTTPS/MQTT adapter.
- **Infrastructure:** Docker Compose для local/staging pilot.

## Источник истины

- Платежи и статусы операций: PostgreSQL.
- Получение успешного статуса оплаты: только server-to-server webhook.
- Активная сессия мойки: контроллер или локальный gateway, затем синхронизация с backend.
- Данные банковских карт не хранятся платформой.

## Границы текущего bootstrap

Реализованы foundation-компоненты. Внешние integrations представлены интерфейсами/заготовками, потому что необходимы договоры, API-ключи и модель оборудования пилотной мойки.
