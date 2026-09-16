from typing import Any

import httpx

from app.integrations.equipment.base import EquipmentExecutionOutcome, EquipmentResult


class GatewayEquipmentProvider:
    """Backend adapter for the authenticated wash-gateway command contract."""

    name = "gateway"

    def __init__(
        self,
        *,
        base_url: str,
        auth_token: str,
        timeout_seconds: float,
        connect_timeout_seconds: float,
        gateway_id: str,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.auth_token = auth_token
        self.gateway_id = gateway_id
        self.timeout = httpx.Timeout(
            timeout_seconds,
            connect=connect_timeout_seconds,
        )

    async def execute_start(self, payload: dict[str, Any]) -> EquipmentResult:
        return await self._execute("START_SESSION", payload)

    async def execute_add_credit(self, payload: dict[str, Any]) -> EquipmentResult:
        return await self._execute("ADD_CREDIT", payload)

    async def _execute(self, operation: str, payload: dict[str, Any]) -> EquipmentResult:
        command_id = str(payload["command_id"])
        request_id = str(payload.get("request_id", payload["idempotency_key"]))
        parameters = {
            key: payload[key]
            for key in (
                "wash_session_id",
                "top_up_id",
                "amount_minor",
                "tariff_version_id",
                "controller_station_id",
                "controller_program_id",
                "expires_at",
            )
            if key in payload and payload[key] is not None
        }
        body = {
            "command_id": command_id,
            "request_id": request_id,
            "station_id": str(payload["station_id"]),
            "operation": operation,
            "created_at": str(payload["created_at"]),
            "parameters": parameters,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/internal/v1/commands",
                    headers={"X-Gateway-Token": self.auth_token},
                    json=body,
                )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            return EquipmentResult(
                outcome=EquipmentExecutionOutcome.UNKNOWN_EXECUTION_STATE,
                code="gateway_communication_unknown",
                message=type(exc).__name__,
            )
        if response.status_code in {401, 403, 404, 409, 422}:
            return EquipmentResult(
                outcome=EquipmentExecutionOutcome.DEFINITIVELY_NOT_EXECUTED,
                code=f"gateway_http_{response.status_code}",
                message="Gateway rejected the command before controller execution",
            )
        if response.status_code >= 500:
            return EquipmentResult(
                outcome=EquipmentExecutionOutcome.UNKNOWN_EXECUTION_STATE,
                code="gateway_server_error",
                message="Gateway server error; reconciliation required",
            )
        try:
            data = response.json()
            gateway_status = data.get("status")
        except ValueError:
            gateway_status = None
            data = {}
        mapping = {
            "CONFIRMED": EquipmentExecutionOutcome.EXECUTED,
            "FAILED": EquipmentExecutionOutcome.DEFINITIVELY_NOT_EXECUTED,
            "UNKNOWN": EquipmentExecutionOutcome.UNKNOWN_EXECUTION_STATE,
            "PENDING": EquipmentExecutionOutcome.UNKNOWN_EXECUTION_STATE,
        }
        outcome = mapping.get(gateway_status, EquipmentExecutionOutcome.UNKNOWN_EXECUTION_STATE)
        return EquipmentResult(
            outcome=outcome,
            code=data.get("code") or "gateway_invalid_result",
            message=data.get("message"),
        )
