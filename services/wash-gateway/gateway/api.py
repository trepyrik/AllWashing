import asyncio
import hmac
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, status

from gateway.controller import ControllerAdapter, FakeControllerAdapter
from gateway.protocol import GatewayCommand, GatewayResult
from gateway.store import CommandStore


@dataclass(frozen=True)
class GatewaySettings:
    gateway_id: str
    auth_token: str
    database_path: str
    backend_url: str = "http://backend:8000"
    backend_auth_token: str = ""
    controller_scenario: str = "success"
    station_map: dict[str, str] | None = None
    heartbeat_interval_seconds: float = 15.0
    heartbeat_timeout_seconds: float = 45.0

    @classmethod
    def from_env(cls) -> "GatewaySettings":
        raw_map = os.getenv("GATEWAY_STATION_MAP", "{}")
        try:
            station_map = json.loads(raw_map)
        except json.JSONDecodeError as exc:
            raise RuntimeError("GATEWAY_STATION_MAP must be valid JSON") from exc
        if not isinstance(station_map, dict) or any(
            not isinstance(key, str) or not isinstance(value, str) or not value
            for key, value in station_map.items()
        ):
            raise RuntimeError(
                "GATEWAY_STATION_MAP must map station UUIDs to non-empty channel keys"
            )
        return cls(
            gateway_id=os.getenv("GATEWAY_ID", "demo-gateway-1"),
            auth_token=os.getenv("GATEWAY_AUTH_TOKEN", "local-gateway-secret"),
            backend_url=os.getenv("GATEWAY_BACKEND_URL", "http://backend:8000"),
            backend_auth_token=os.getenv(
                "GATEWAY_BACKEND_AUTH_TOKEN", os.getenv("GATEWAY_AUTH_TOKEN", "")
            ),
            database_path=os.getenv("GATEWAY_DATABASE_PATH", "/data/gateway.sqlite3"),
            controller_scenario=os.getenv("GATEWAY_FAKE_CONTROLLER_SCENARIO", "success"),
            station_map=station_map,
            heartbeat_interval_seconds=float(os.getenv("GATEWAY_HEARTBEAT_INTERVAL_SECONDS", "15")),
            heartbeat_timeout_seconds=float(os.getenv("GATEWAY_HEARTBEAT_TIMEOUT_SECONDS", "45")),
        )


def create_app(
    settings: GatewaySettings,
    *,
    controller: ControllerAdapter | None = None,
    store: CommandStore | None = None,
) -> FastAPI:
    command_store = store or CommandStore(settings.database_path)
    adapter = controller or FakeControllerAdapter(settings.controller_scenario)
    state: dict[str, object] = {"last_heartbeat": None, "controller_online": False}

    async def heartbeat_loop() -> None:
        while True:
            try:
                online = await adapter.heartbeat()
                state["controller_online"] = online
                if online:
                    state["last_heartbeat"] = datetime.now(UTC)
                if settings.backend_auth_token and settings.station_map:
                    station_items = [
                        {
                            "station_id": station_id,
                            "controller_station_id": controller_station_id,
                            "controller_online": online,
                        }
                        for station_id, controller_station_id in settings.station_map.items()
                    ]
                    async with httpx.AsyncClient(timeout=5.0) as client:
                        await client.post(
                            f"{settings.backend_url.rstrip('/')}/api/v1/internal/equipment/heartbeat",
                            headers={"X-Gateway-Token": settings.backend_auth_token},
                            json={
                                "gateway_id": settings.gateway_id,
                                "controller_online": online,
                                "stations": station_items,
                            },
                        )
            except Exception:
                state["controller_online"] = False
            await asyncio.sleep(settings.heartbeat_interval_seconds)

    app = FastAPI(title="AllWashing Wash Gateway", version="0.2.0")

    @app.on_event("startup")
    async def start_heartbeat() -> None:
        state["heartbeat_task"] = asyncio.create_task(heartbeat_loop())

    @app.on_event("shutdown")
    async def stop_heartbeat() -> None:
        task = state.get("heartbeat_task")
        if isinstance(task, asyncio.Task):
            task.cancel()
        command_store.close()

    async def authorize_gateway(
        x_gateway_token: Annotated[str | None, Header()] = None,
    ) -> None:
        if not x_gateway_token or not hmac.compare_digest(x_gateway_token, settings.auth_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Gateway authentication failed",
            )

    @app.get("/health")
    async def health() -> dict[str, object]:
        last_heartbeat = state["last_heartbeat"]
        fresh = (
            isinstance(last_heartbeat, datetime)
            and (datetime.now(UTC) - last_heartbeat).total_seconds()
            <= settings.heartbeat_timeout_seconds
        )
        return {
            "status": "ok" if fresh else "degraded",
            "gateway_id": settings.gateway_id,
            "controller_online": bool(state["controller_online"]) and fresh,
            "last_heartbeat_at": (
                last_heartbeat.isoformat() if isinstance(last_heartbeat, datetime) else None
            ),
        }

    @app.post("/internal/v1/commands", response_model=GatewayResult)
    async def execute_command(
        command: GatewayCommand,
        _: None = Depends(authorize_gateway),
    ) -> GatewayResult:
        replay = command_store.begin(command)
        if replay is not None:
            return replay
        if command.station_id not in (settings.station_map or {}):
            result = GatewayResult.failed(
                command_id=command.command_id,
                request_id=command.request_id,
                code="station_mapping_missing",
                message="No gateway-to-controller mapping exists for station",
            )
            command_store.finish(command, result)
            return result
        try:
            result = await adapter.execute(
                operation=command.operation,
                station_key=(settings.station_map or {})[command.station_id],
                parameters=command.parameters,
                command_id=command.command_id,
                request_id=command.request_id,
            )
        except Exception:
            result = GatewayResult.unknown(
                command_id=command.command_id,
                request_id=command.request_id,
                code="controller_communication_unknown",
                message="Controller communication ended ambiguously",
            )
        command_store.finish(command, result)
        return result

    return app
