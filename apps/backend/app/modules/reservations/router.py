from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.modules.reservations.schemas import ReservationResponse
from app.modules.reservations.service import cancel_reservation, create_reservation, get_reservation
from app.modules.users.models import User

router = APIRouter(tags=["reservations"])
Db = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.post(
    "/stations/{station_id}/reservations",
    response_model=ReservationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def reserve_station(station_id: UUID, db: Db, user: CurrentUser) -> ReservationResponse:
    return await create_reservation(db, station_id=station_id, user_id=user.id)


@router.post("/reservations/{reservation_id}/cancel", response_model=ReservationResponse)
async def cancel(reservation_id: UUID, db: Db, user: CurrentUser) -> ReservationResponse:
    return await cancel_reservation(db, reservation_id=reservation_id, user_id=user.id)


@router.get("/reservations/{reservation_id}", response_model=ReservationResponse)
async def read(reservation_id: UUID, db: Db, user: CurrentUser) -> ReservationResponse:
    return await get_reservation(db, reservation_id=reservation_id, user_id=user.id)
