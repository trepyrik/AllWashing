from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol


class EquipmentExecutionOutcome(StrEnum):
    EXECUTED = "EXECUTED"
    DEFINITIVELY_NOT_EXECUTED = "DEFINITIVELY_NOT_EXECUTED"
    RETRYABLE_NOT_EXECUTED = "RETRYABLE_NOT_EXECUTED"
    UNKNOWN_EXECUTION_STATE = "UNKNOWN_EXECUTION_STATE"
    ALREADY_EXECUTED = "ALREADY_EXECUTED"


@dataclass(frozen=True)
class EquipmentResult:
    outcome: EquipmentExecutionOutcome
    code: str | None = None
    message: str | None = None

    @property
    def success(self) -> bool:
        return self.outcome in {
            EquipmentExecutionOutcome.EXECUTED,
            EquipmentExecutionOutcome.ALREADY_EXECUTED,
        }

    @property
    def already_executed(self) -> bool:
        return self.outcome == EquipmentExecutionOutcome.ALREADY_EXECUTED

    @property
    def retryable(self) -> bool:
        return self.outcome == EquipmentExecutionOutcome.RETRYABLE_NOT_EXECUTED


class EquipmentProvider(Protocol):
    name: str

    async def execute_start(self, payload: dict[str, Any]) -> EquipmentResult: ...

    async def execute_add_credit(self, payload: dict[str, Any]) -> EquipmentResult: ...
