from typing import Any, Literal

from app.integrations.equipment.base import EquipmentResult

FakeEquipmentScenario = Literal[
    "success", "station_busy", "gateway_unavailable", "acknowledgement_lost"
]


class FakeEquipmentProvider:
    name = "fake"

    def __init__(self, scenario: FakeEquipmentScenario = "success") -> None:
        self.scenario = scenario
        self.executed_keys: set[str] = set()

    async def execute_start(self, payload: dict[str, Any]) -> EquipmentResult:
        key = str(payload["idempotency_key"])
        if key in self.executed_keys:
            return EquipmentResult(success=True, already_executed=True, code="ALREADY_EXECUTED")
        if self.scenario == "station_busy":
            return EquipmentResult(success=False, code="station_busy", message="Station busy")
        if self.scenario == "gateway_unavailable":
            return EquipmentResult(
                success=False,
                retryable=True,
                code="gateway_unavailable",
                message="Gateway unavailable",
            )
        self.executed_keys.add(key)
        if self.scenario == "acknowledgement_lost":
            return EquipmentResult(
                success=False,
                retryable=True,
                code="acknowledgement_lost",
                message="Execution acknowledgement lost",
            )
        return EquipmentResult(success=True)
