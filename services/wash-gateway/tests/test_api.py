from datetime import UTC, datetime

from fastapi.testclient import TestClient

from gateway.api import GatewaySettings, create_app
from gateway.controller import FakeControllerAdapter
from gateway.protocol import CommandOperation
from gateway.store import CommandStore


def _command(command_id: str = "cmd-1") -> dict[str, object]:
    return {
        "command_id": command_id,
        "request_id": f"request-{command_id}",
        "station_id": "station-1",
        "operation": CommandOperation.START_SESSION,
        "created_at": datetime.now(UTC).isoformat(),
        "parameters": {"amount_minor": 1000},
    }


def test_gateway_auth_mapping_and_durable_replay(tmp_path) -> None:
    store = CommandStore(str(tmp_path / "gateway.sqlite3"))
    app = create_app(
        GatewaySettings(
            gateway_id="gateway-1",
            auth_token="secret",
            database_path=str(tmp_path / "gateway.sqlite3"),
            station_map={"station-1": "channel-7"},
        ),
        store=store,
    )
    with TestClient(app) as client:
        unauthenticated = client.post("/internal/v1/commands", json=_command())
        assert unauthenticated.status_code == 401
        first = client.post(
            "/internal/v1/commands", json=_command(), headers={"X-Gateway-Token": "secret"}
        )
        duplicate = client.post(
            "/internal/v1/commands", json=_command(), headers={"X-Gateway-Token": "secret"}
        )
    assert first.status_code == duplicate.status_code == 200
    assert first.json() == duplicate.json()
    assert first.json()["status"] == "CONFIRMED"


def test_missing_mapping_is_definitive_failure(tmp_path) -> None:
    app = create_app(
        GatewaySettings(
            gateway_id="gateway-1",
            auth_token="secret",
            database_path=str(tmp_path / "gateway.sqlite3"),
            station_map={},
        )
    )
    with TestClient(app) as client:
        response = client.post(
            "/internal/v1/commands", json=_command(), headers={"X-Gateway-Token": "secret"}
        )
    assert response.json()["status"] == "FAILED"
    assert response.json()["code"] == "station_mapping_missing"


def test_add_credit_unknown_is_replayed_without_blind_retry(tmp_path) -> None:
    app = create_app(
        GatewaySettings(
            gateway_id="gateway-1",
            auth_token="secret",
            database_path=str(tmp_path / "gateway.sqlite3"),
            station_map={"station-1": "channel-7"},
        ),
        controller=FakeControllerAdapter("unknown"),
    )
    with TestClient(app) as client:
        first = client.post(
            "/internal/v1/commands",
            json={**_command("credit-1"), "operation": "ADD_CREDIT"},
            headers={"X-Gateway-Token": "secret"},
        )
        duplicate = client.post(
            "/internal/v1/commands",
            json={**_command("credit-1"), "operation": "ADD_CREDIT"},
            headers={"X-Gateway-Token": "secret"},
        )
    assert first.json()["status"] == "UNKNOWN"
    assert duplicate.json() == first.json()
