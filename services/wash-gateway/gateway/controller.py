import asyncio
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from gateway.protocol import CommandOperation, GatewayResult


@dataclass(frozen=True)
class StartCommand:
    command_id: str
    station_id: str
    credit_minor: int
    idempotency_key: str


class DemoController:
    def start(self, command: StartCommand) -> None:
        if command.credit_minor <= 0:
            raise ValueError("credit must be positive")
        print(f"[DEMO CONTROLLER] station={command.station_id} credit_minor={command.credit_minor}")


class ControllerAdapter(Protocol):
    async def execute(
        self,
        *,
        operation: CommandOperation,
        station_key: str,
        parameters: dict[str, Any],
        command_id: str,
        request_id: str,
    ) -> GatewayResult: ...

    async def heartbeat(self) -> bool: ...


class FakeControllerScenario(StrEnum):
    SUCCESS = "success"
    DEFINITIVE_FAILURE = "definitive_failure"
    UNKNOWN = "unknown"
    DELAYED_SUCCESS = "delayed_success"


class FakeControllerAdapter:
    """Deterministic controller for local acceptance and gateway tests."""

    def __init__(self, scenario: str = FakeControllerScenario.SUCCESS) -> None:
        self.scenario = FakeControllerScenario(scenario)
        self.executed: set[str] = set()

    async def execute(
        self,
        *,
        operation: CommandOperation,
        station_key: str,
        parameters: dict[str, Any],
        command_id: str,
        request_id: str,
    ) -> GatewayResult:
        if self.scenario == FakeControllerScenario.DELAYED_SUCCESS:
            await asyncio.sleep(0.05)
        if self.scenario == FakeControllerScenario.DEFINITIVE_FAILURE:
            return GatewayResult.failed(
                command_id=command_id,
                request_id=request_id,
                code="controller_rejected",
                message="Fake controller rejected the command",
            )
        if self.scenario == FakeControllerScenario.UNKNOWN:
            self.executed.add(command_id)
            return GatewayResult.unknown(
                command_id=command_id,
                request_id=request_id,
                code="controller_ack_timeout",
                message="Controller acknowledgement was lost",
            )
        already_executed = command_id in self.executed
        self.executed.add(command_id)
        return GatewayResult.confirmed(
            command_id=command_id,
            request_id=request_id,
            code="already_executed" if already_executed else None,
            message=f"{operation.value} accepted by fake controller at {station_key}",
        )

    async def heartbeat(self) -> bool:
        return True
