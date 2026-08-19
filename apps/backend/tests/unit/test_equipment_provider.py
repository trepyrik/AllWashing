import pytest

from app.integrations.equipment.base import EquipmentExecutionOutcome
from app.integrations.equipment.fake import FakeEquipmentProvider


@pytest.mark.asyncio
async def test_fake_equipment_command_is_idempotent() -> None:
    provider = FakeEquipmentProvider()
    payload = {"idempotency_key": "session-1:start"}

    first = await provider.execute_start(payload)
    duplicate = await provider.execute_start(payload)

    assert first.success and not first.already_executed
    assert duplicate.success and duplicate.already_executed


@pytest.mark.asyncio
async def test_lost_ack_becomes_already_executed_on_retry() -> None:
    provider = FakeEquipmentProvider("acknowledgement_lost")
    payload = {"idempotency_key": "session-2:start"}

    first = await provider.execute_start(payload)
    retry = await provider.execute_start(payload)

    assert first.outcome == EquipmentExecutionOutcome.UNKNOWN_EXECUTION_STATE
    assert not first.retryable and not first.success
    assert retry.success and retry.already_executed
