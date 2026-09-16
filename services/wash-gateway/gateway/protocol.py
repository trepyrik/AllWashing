from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class CommandOperation(StrEnum):
    START_SESSION = "START_SESSION"
    ADD_CREDIT = "ADD_CREDIT"


class CommandState(StrEnum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class GatewayCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: str = Field(min_length=1, max_length=120)
    request_id: str = Field(min_length=1, max_length=160)
    station_id: str = Field(min_length=1, max_length=120)
    operation: CommandOperation
    created_at: datetime
    parameters: dict[str, Any] = Field(default_factory=dict)


class GatewayResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: str
    request_id: str
    status: CommandState
    code: str | None = None
    message: str | None = None

    @classmethod
    def confirmed(
        cls,
        *,
        command_id: str,
        request_id: str,
        code: str | None = None,
        message: str | None = None,
    ) -> "GatewayResult":
        return cls(
            command_id=command_id,
            request_id=request_id,
            status=CommandState.CONFIRMED,
            code=code,
            message=message,
        )

    @classmethod
    def failed(
        cls, *, command_id: str, request_id: str, code: str, message: str
    ) -> "GatewayResult":
        return cls(
            command_id=command_id,
            request_id=request_id,
            status=CommandState.FAILED,
            code=code,
            message=message,
        )

    @classmethod
    def unknown(
        cls, *, command_id: str, request_id: str, code: str, message: str
    ) -> "GatewayResult":
        return cls(
            command_id=command_id,
            request_id=request_id,
            status=CommandState.UNKNOWN,
            code=code,
            message=message,
        )
