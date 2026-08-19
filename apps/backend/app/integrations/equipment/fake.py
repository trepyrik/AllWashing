from typing import Any, Literal

from app.integrations.equipment.base import EquipmentExecutionOutcome, EquipmentResult

FakeEquipmentScenario = Literal[
    "success", "station_busy", "gateway_unavailable", "acknowledgement_lost"
]


class FakeEquipmentProvider:
    name = "fake"

    def __init__(self, scenario: FakeEquipmentScenario = "success") -> None:
        self.scenario = scenario
        self.executed_keys: set[str] = set()

    async def execute_start(self, payload: dict[str, Any]) -> EquipmentResult:
        return await self._execute(payload)

    async def execute_add_credit(self, payload: dict[str, Any]) -> EquipmentResult:
        return await self._execute(payload)

    async def _execute(self, payload: dict[str, Any]) -> EquipmentResult:
        key = str(payload["idempotency_key"])
        if key in self.executed_keys:
            return EquipmentResult(
                outcome=EquipmentExecutionOutcome.ALREADY_EXECUTED,
                code="ALREADY_EXECUTED",
            )
        if self.scenario == "station_busy":
            return EquipmentResult(
                outcome=EquipmentExecutionOutcome.DEFINITIVELY_NOT_EXECUTED,
                code="station_busy",
                message="Station busy",
            )
        if self.scenario == "gateway_unavailable":
            return EquipmentResult(
                outcome=EquipmentExecutionOutcome.RETRYABLE_NOT_EXECUTED,
                code="gateway_unavailable",
                message="Gateway unavailable",
            )
        self.executed_keys.add(key)
        if self.scenario == "acknowledgement_lost":
            return EquipmentResult(
                outcome=EquipmentExecutionOutcome.UNKNOWN_EXECUTION_STATE,
                code="acknowledgement_lost",
                message="Execution acknowledgement lost",
            )
        return EquipmentResult(outcome=EquipmentExecutionOutcome.EXECUTED)
