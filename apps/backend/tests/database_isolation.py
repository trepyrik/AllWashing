import os
from dataclasses import dataclass
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy.engine import URL, make_url

RESET_ALLOWED_VALUE = "true"
PROTECTED_DATABASES = frozenset({"allwashing", "postgres", "template0", "template1"})


@dataclass(frozen=True)
class TestDatabaseConfiguration:
    runtime_url: URL
    test_url: URL

    @property
    def database_name(self) -> str:
        assert self.test_url.database is not None
        return self.test_url.database


def validate_test_database_configuration(
    *,
    app_env: str | None,
    runtime_database_url: str | None,
    test_database_url: str | None,
    reset_allowed: str | None,
) -> TestDatabaseConfiguration:
    if reset_allowed != RESET_ALLOWED_VALUE:
        raise RuntimeError(
            "Backend tests require BACKEND_TEST_DATABASE_RESET_ALLOWED=true; "
            "the selected test database is dropped and recreated"
        )
    if not runtime_database_url:
        raise RuntimeError("BACKEND_DATABASE_URL must identify the non-test runtime database")
    if not test_database_url:
        raise RuntimeError("BACKEND_TEST_DATABASE_URL must be configured explicitly")

    runtime_url = make_url(runtime_database_url)
    test_url = make_url(test_database_url)
    if not test_url.drivername.startswith("postgresql"):
        raise RuntimeError("Backend integration tests require a dedicated PostgreSQL test database")
    if not test_url.database:
        raise RuntimeError("BACKEND_TEST_DATABASE_URL must include a database name")

    database_name = test_url.database.lower()
    if database_name in PROTECTED_DATABASES or not database_name.endswith("_test"):
        raise RuntimeError("The resettable database name must end in '_test' and be non-production")
    if runtime_url == test_url and app_env != "test":
        raise RuntimeError("Development runtime and resettable test database URLs must differ")
    return TestDatabaseConfiguration(runtime_url=runtime_url, test_url=test_url)


def load_test_database_configuration() -> TestDatabaseConfiguration:
    return validate_test_database_configuration(
        app_env=os.getenv("APP_ENV"),
        runtime_database_url=os.getenv("BACKEND_DATABASE_URL"),
        test_database_url=os.getenv("BACKEND_TEST_DATABASE_URL"),
        reset_allowed=os.getenv("BACKEND_TEST_DATABASE_RESET_ALLOWED"),
    )


def configure_test_environment(configuration: TestDatabaseConfiguration) -> None:
    os.environ["APP_ENV"] = "test"
    os.environ["BACKEND_DEV_AUTH_DIAGNOSTICS"] = "false"
    os.environ["BACKEND_DATABASE_URL"] = configuration.test_url.render_as_string(
        hide_password=False
    )
    os.environ.setdefault("BACKEND_SECRET_KEY", "test-secret-key-that-is-at-least-32-characters")
    os.environ.setdefault("BACKEND_REDIS_URL", "redis://localhost:6379/15")
    os.environ.setdefault(
        "BACKEND_FAKE_PAYMENT_WEBHOOK_SECRET",
        "test-only-fake-payment-webhook-secret",
    )


def recreate_and_migrate_test_database(configuration: TestDatabaseConfiguration) -> None:
    database_name = configuration.database_name
    admin_url = configuration.test_url.set(
        drivername="postgresql",
        database="postgres",
    )
    with psycopg.connect(admin_url.render_as_string(hide_password=False), autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database_name))
        )
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))

    backend_root = Path(__file__).resolve().parents[1]
    alembic_config = Config(str(backend_root / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(backend_root / "migrations"))
    command.upgrade(alembic_config, "head")
