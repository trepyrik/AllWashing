import pytest

from tests.database_isolation import validate_test_database_configuration


def test_rejects_missing_explicit_reset_authorization() -> None:
    with pytest.raises(RuntimeError, match="RESET_ALLOWED"):
        validate_test_database_configuration(
            app_env="development",
            runtime_database_url="postgresql+asyncpg://user:pass@postgres/allwashing",
            test_database_url="postgresql+asyncpg://user:pass@postgres/allwashing_test",
            reset_allowed=None,
        )


@pytest.mark.parametrize("database_name", ["allwashing", "postgres", "customer_data"])
def test_rejects_protected_or_ambiguously_named_database(database_name: str) -> None:
    with pytest.raises(RuntimeError, match="must end in '_test'"):
        validate_test_database_configuration(
            app_env="development",
            runtime_database_url="postgresql+asyncpg://user:pass@postgres/allwashing",
            test_database_url=f"postgresql+asyncpg://user:pass@postgres/{database_name}",
            reset_allowed="true",
        )


def test_accepts_explicit_dedicated_test_database() -> None:
    configuration = validate_test_database_configuration(
        app_env="development",
        runtime_database_url="postgresql+asyncpg://user:pass@postgres/allwashing",
        test_database_url="postgresql+asyncpg://user:pass@postgres/allwashing_test",
        reset_allowed="true",
    )

    assert configuration.database_name == "allwashing_test"
