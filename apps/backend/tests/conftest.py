from tests.database_isolation import (
    configure_test_environment,
    load_test_database_configuration,
    recreate_and_migrate_test_database,
)

test_database_configuration = load_test_database_configuration()
configure_test_environment(test_database_configuration)


def pytest_sessionstart() -> None:
    recreate_and_migrate_test_database(test_database_configuration)
