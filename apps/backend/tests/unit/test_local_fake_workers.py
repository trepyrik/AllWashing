from contextlib import asynccontextmanager
from typing import Any

import pytest

from app.core.config import Settings
from app.integrations.equipment.fake import FakeEquipmentProvider
from app.modules.payment_accounts.credentials import InMemoryPaymentCredentialResolver
from scripts import run_local_fake_workers

SECRET_KEY = "local-worker-test-secret-that-is-at-least-32-characters"  # gitleaks:allow
FAKE_WEBHOOK_SECRET = "local-worker-test-fake-webhook-secret"  # gitleaks:allow


def fake_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "secret_key": SECRET_KEY,
        "env": "development",
        "payment_provider": "fake",
        "payment_provider_mode": "sandbox",
        "allow_fake_payment_provider": True,
        "fake_payment_webhook_secret": FAKE_WEBHOOK_SECRET,
        "equipment_provider": "fake",
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.parametrize("environment", ["test", "staging"])
def test_local_fake_worker_rejects_every_non_development_environment(
    environment: str,
) -> None:
    with pytest.raises(RuntimeError, match="APP_ENV=development"):
        run_local_fake_workers.ensure_local_fake_worker_allowed(fake_settings(env=environment))


def test_local_fake_worker_rejects_production_before_provider_checks() -> None:
    settings = Settings(
        secret_key=SECRET_KEY,
        env="production",
        payment_provider="future-acquirer",
        payment_provider_mode="production",
        allow_fake_payment_provider=False,
        payment_return_base_url="https://app.example.test/payments/return",
        payment_webhook_base_url="https://api.example.test/payments/webhooks",
        payment_provider_api_key="provider-api-key",
        payment_provider_webhook_secret="provider-webhook-secret",
        equipment_provider="future-gateway",
    )

    with pytest.raises(RuntimeError, match="APP_ENV=development"):
        run_local_fake_workers.ensure_local_fake_worker_allowed(settings)


def test_local_fake_worker_rejects_non_fake_payment_or_equipment() -> None:
    non_fake_payment = Settings(
        secret_key=SECRET_KEY,
        env="development",
        payment_provider="future-acquirer",
        payment_provider_mode="sandbox",
        allow_fake_payment_provider=True,
        payment_return_base_url="http://localhost:8080/payments/return",
        payment_webhook_base_url="http://localhost:8000/api/v1/payments/webhooks",
        payment_provider_api_key="provider-api-key",
        payment_provider_webhook_secret="provider-webhook-secret",
        equipment_provider="fake",
    )
    with pytest.raises(RuntimeError, match="fake sandbox payment"):
        run_local_fake_workers.ensure_local_fake_worker_allowed(non_fake_payment)

    with pytest.raises(RuntimeError, match="BACKEND_EQUIPMENT_PROVIDER=fake"):
        run_local_fake_workers.ensure_local_fake_worker_allowed(
            fake_settings(equipment_provider="future-gateway")
        )


@pytest.mark.asyncio
async def test_worker_iteration_processes_bounded_phases_in_dependency_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    sessions: list[object] = []
    settings = fake_settings(payment_settlement_batch_size=7)
    equipment_provider = FakeEquipmentProvider()
    credential_resolver = InMemoryPaymentCredentialResolver()

    @asynccontextmanager
    async def session_factory():
        session = object()
        sessions.append(session)
        yield session

    async def process_equipment(db, *, equipment_provider, limit, newest_first):
        assert db is sessions[0]
        assert equipment_provider is not None
        assert limit == 7
        assert newest_first is True
        events.append("equipment")
        return 2

    class SettlementProcessor:
        def __init__(self, db, *, credential_resolver, settings):
            assert db is sessions[1]
            assert credential_resolver is not None
            assert settings is not None

        async def process_available(self):
            events.append("settlement")
            return 3

    class ReconciliationProcessor:
        def __init__(self, db, *, credential_resolver, settings):
            assert db is sessions[2]
            assert credential_resolver is not None
            assert settings is not None

        async def process_available(self):
            events.append("reconciliation")
            return 4

    monkeypatch.setattr(run_local_fake_workers, "process_available_commands", process_equipment)
    monkeypatch.setattr(
        run_local_fake_workers,
        "PaymentSettlementProcessor",
        SettlementProcessor,
    )
    monkeypatch.setattr(
        run_local_fake_workers,
        "PaymentReconciliationProcessor",
        ReconciliationProcessor,
    )

    result = await run_local_fake_workers.run_worker_iteration(
        settings=settings,
        equipment_provider=equipment_provider,
        credential_resolver=credential_resolver,
        session_factory=session_factory,
    )

    assert events == ["equipment", "settlement", "reconciliation"]
    assert len(sessions) == 3
    assert result == run_local_fake_workers.LocalWorkerIteration(2, 3, 4)
    assert result.processed == 9


@pytest.mark.asyncio
async def test_worker_iteration_isolates_a_failed_phase_and_continues(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    @asynccontextmanager
    async def session_factory():
        yield object()

    async def failed_equipment(*args, **kwargs):
        raise RuntimeError("sensitive development database detail")

    class SettlementProcessor:
        def __init__(self, *args, **kwargs):
            pass

        async def process_available(self):
            return 1

    class ReconciliationProcessor:
        def __init__(self, *args, **kwargs):
            pass

        async def process_available(self):
            return 2

    monkeypatch.setattr(run_local_fake_workers, "process_available_commands", failed_equipment)
    monkeypatch.setattr(
        run_local_fake_workers,
        "PaymentSettlementProcessor",
        SettlementProcessor,
    )
    monkeypatch.setattr(
        run_local_fake_workers,
        "PaymentReconciliationProcessor",
        ReconciliationProcessor,
    )

    result = await run_local_fake_workers.run_worker_iteration(
        settings=fake_settings(),
        equipment_provider=FakeEquipmentProvider(),
        credential_resolver=InMemoryPaymentCredentialResolver(),
        session_factory=session_factory,
    )

    assert result == run_local_fake_workers.LocalWorkerIteration(0, 1, 2)
    output = capsys.readouterr().out
    assert "phase=equipment error_type=RuntimeError" in output
    assert "sensitive development database detail" not in output


@pytest.mark.asyncio
async def test_worker_loop_fails_closed_before_opening_a_database_session() -> None:
    opened = False

    @asynccontextmanager
    async def forbidden_session_factory():
        nonlocal opened
        opened = True
        yield object()

    with pytest.raises(RuntimeError, match="APP_ENV=development"):
        await run_local_fake_workers.run_worker_loop(
            settings=fake_settings(env="staging"),
            interval_seconds=1,
            once=True,
            session_factory=forbidden_session_factory,
        )

    assert opened is False
