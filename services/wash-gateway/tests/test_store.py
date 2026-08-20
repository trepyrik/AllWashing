from gateway.store import CommandStore


def test_idempotency_store(tmp_path) -> None:
    store = CommandStore(str(tmp_path / "gateway.sqlite3"))
    assert not store.was_executed("session-1:start")
    store.mark_executed(idempotency_key="session-1:start", command_id="cmd-1")
    assert store.was_executed("session-1:start")
    store.mark_executed(idempotency_key="session-1:start", command_id="cmd-2")
    assert store.was_executed("session-1:start")
