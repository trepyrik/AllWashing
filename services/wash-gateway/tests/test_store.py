from datetime import UTC, datetime

from gateway.protocol import CommandOperation, CommandState, GatewayCommand, GatewayResult
from gateway.store import CommandStore


def test_idempotency_store(tmp_path) -> None:
    store = CommandStore(str(tmp_path / "gateway.sqlite3"))
    assert not store.was_executed("session-1:start")
    store.mark_executed(idempotency_key="session-1:start", command_id="cmd-1")
    assert store.was_executed("session-1:start")
    store.mark_executed(idempotency_key="session-1:start", command_id="cmd-2")
    assert store.was_executed("session-1:start")


def test_command_ledger_replays_confirmed_result(tmp_path) -> None:
    store = CommandStore(str(tmp_path / "gateway.sqlite3"))
    command = GatewayCommand(
        command_id="cmd-1",
        request_id="request-1",
        station_id="station-1",
        operation=CommandOperation.START_SESSION,
        created_at=datetime.now(UTC),
        parameters={"amount_minor": 1000},
    )
    assert store.begin(command) is None
    result = GatewayResult.confirmed(command_id="cmd-1", request_id="request-1")
    store.finish(command, result)
    assert store.begin(command) == result
    assert result.status == CommandState.CONFIRMED
