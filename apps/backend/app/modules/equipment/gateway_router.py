import hmac
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.modules.car_washes.models import WashStation
from app.modules.equipment.models import EquipmentCommand

router = APIRouter(prefix="/internal/equipment", tags=["internal-equipment"])
Db = Annotated[AsyncSession, Depends(get_db)]


class GatewayHeartbeatStation(BaseModel):
    station_id: UUID
    controller_station_id: str = Field(min_length=1, max_length=120)
    controller_online: bool


class GatewayHeartbeat(BaseModel):
    gateway_id: str = Field(min_length=1, max_length=120)
    controller_online: bool
    stations: list[GatewayHeartbeatStation] = Field(default_factory=list, max_length=500)


async def _authorize(
    x_gateway_token: Annotated[str | None, Header()] = None,
) -> None:
    configured = get_settings().equipment_gateway_auth_token
    expected = configured.get_secret_value() if configured else ""
    if not expected or not x_gateway_token or not hmac.compare_digest(x_gateway_token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Gateway authentication failed",
        )


@router.post("/heartbeat", dependencies=[Depends(_authorize)])
async def gateway_heartbeat(payload: GatewayHeartbeat, db: Db) -> dict[str, object]:
    settings = get_settings()
    if payload.gateway_id != settings.equipment_gateway_id:
        raise HTTPException(status_code=403, detail="Unknown gateway")
    now = datetime.now(UTC)
    updated = 0
    for item in payload.stations:
        station = await db.get(WashStation, item.station_id)
        if station is None or station.controller_station_id != item.controller_station_id:
            continue
        station.equipment_status = "ONLINE" if item.controller_online else "OFFLINE"
        station.last_seen_at = now
        updated += 1
    await db.commit()
    return {"gateway_id": payload.gateway_id, "updated_stations": updated, "received_at": now}


class EquipmentOperationalResponse(BaseModel):
    station_id: UUID
    car_wash_id: UUID
    station_number: int
    station_name: str | None
    controller_station_id: str | None
    gateway_id: str | None
    gateway_status: str
    controller_status: str
    station_status: str
    last_heartbeat_at: datetime | None
    last_command: dict[str, object] | None


def _live_status(station: WashStation) -> str:
    if station.last_seen_at is None:
        return "UNKNOWN"
    if station.last_seen_at < datetime.now(UTC) - timedelta(
        seconds=get_settings().equipment_heartbeat_timeout_seconds
    ):
        return "OFFLINE"
    return station.equipment_status


async def list_operational_equipment(
    db: AsyncSession, *, company_ids: list[UUID] | None = None
) -> list[EquipmentOperationalResponse]:
    query = select(WashStation).order_by(WashStation.car_wash_id, WashStation.number)
    if company_ids is not None:
        from app.modules.car_washes.models import CarWash

        query = query.join(CarWash).where(CarWash.company_id.in_(company_ids))
    stations = list((await db.scalars(query)).all())
    result: list[EquipmentOperationalResponse] = []
    for station in stations:
        command = await db.scalar(
            select(EquipmentCommand)
            .where(EquipmentCommand.station_id == station.id)
            .order_by(EquipmentCommand.created_at.desc())
            .limit(1)
        )
        command_data: dict[str, Any] | None = None
        if command is not None:
            command_data = {
                "command_id": str(command.id),
                "operation": command.command_type.value,
                "status": command.status.value,
                "outcome": command.execution_outcome.value if command.execution_outcome else None,
                "wash_session_id": str(command.wash_session_id),
                "created_at": command.created_at,
                "executed_at": command.executed_at,
                "last_error": command.last_error,
            }
        live = _live_status(station)
        gateway_status = (
            "OFFLINE" if live == "OFFLINE" else ("UNKNOWN" if live == "UNKNOWN" else "ONLINE")
        )
        result.append(
            EquipmentOperationalResponse(
                station_id=station.id,
                car_wash_id=station.car_wash_id,
                station_number=station.number,
                station_name=station.name,
                controller_station_id=station.controller_station_id,
                gateway_id=(
                    command.gateway_id
                    if command and command.gateway_id
                    else get_settings().equipment_gateway_id
                ),
                gateway_status=gateway_status,
                controller_status=live,
                station_status=station.status.value,
                last_heartbeat_at=station.last_seen_at,
                last_command=command_data,
            )
        )
    return result
