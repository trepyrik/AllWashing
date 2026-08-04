from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class EquipmentResult:
    success: bool
    already_executed: bool = False
    retryable: bool = False
    code: str | None = None
    message: str | None = None


class EquipmentProvider(Protocol):
    name: str

    async def execute_start(self, payload: dict[str, Any]) -> EquipmentResult: ...
