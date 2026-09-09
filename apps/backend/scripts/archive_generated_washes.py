"""Safely deactivate unreferenced generated test washes.

The runtime database accumulated test fixtures from older acceptance runs. This
script is deliberately explicit and dry-run by default. It never deletes rows,
stations, subscriptions, payments, or customer history.
"""

import argparse
import asyncio
import re
from dataclasses import dataclass

from sqlalchemy import select, update

import app.db.models  # noqa: F401
from app.core.config import AppEnvironment, get_settings
from app.core.database import SessionFactory
from app.modules.car_washes.models import CarWash, WashStation
from app.modules.equipment.models import EquipmentCommand
from app.modules.payment_accounts.models import PaymentProviderAccount
from app.modules.payments.models import PaymentTransaction
from app.modules.reservations.models import StationReservation
from app.modules.wash_sessions.models import WashSession

GENERATED_WASH_RE = re.compile(
    r"^(?:Test|Merchant|Top-up) Wash [0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
GENERATED_LATITUDE = 53.9
GENERATED_LONGITUDE = 27.56


@dataclass(frozen=True)
class ArchiveResult:
    candidates: int
    referenced: int
    safe_to_deactivate: int
    deactivated: int


def is_generated_development_wash(wash: CarWash) -> bool:
    return (
        wash.is_integrated
        and wash.is_active
        and wash.external_source is None
        and wash.latitude == GENERATED_LATITUDE
        and wash.longitude == GENERATED_LONGITUDE
        and GENERATED_WASH_RE.fullmatch(wash.name) is not None
    )


async def archive_generated_washes(*, apply: bool) -> ArchiveResult:
    async with SessionFactory() as session:
        candidates = [
            wash
            for wash in (
                await session.scalars(
                    select(CarWash).where(
                        CarWash.is_integrated.is_(True),
                        CarWash.is_active.is_(True),
                        CarWash.external_source.is_(None),
                    )
                )
            ).all()
            if is_generated_development_wash(wash)
        ]
        candidate_ids = [wash.id for wash in candidates]
        if not candidate_ids:
            return ArchiveResult(0, 0, 0, 0)

        referenced_ids: set = set()
        referenced_ids.update(
            (
                await session.scalars(
                    select(WashStation.car_wash_id)
                    .join(StationReservation, StationReservation.station_id == WashStation.id)
                    .where(WashStation.car_wash_id.in_(candidate_ids))
                )
            ).all()
        )
        referenced_ids.update(
            (
                await session.scalars(
                    select(PaymentTransaction.car_wash_id).where(
                        PaymentTransaction.car_wash_id.in_(candidate_ids)
                    )
                )
            ).all()
        )
        referenced_ids.update(
            (
                await session.scalars(
                    select(WashStation.car_wash_id)
                    .join(PaymentTransaction, PaymentTransaction.station_id == WashStation.id)
                    .where(WashStation.car_wash_id.in_(candidate_ids))
                )
            ).all()
        )
        referenced_ids.update(
            (
                await session.scalars(
                    select(WashStation.car_wash_id)
                    .join(WashSession, WashSession.station_id == WashStation.id)
                    .where(WashStation.car_wash_id.in_(candidate_ids))
                )
            ).all()
        )
        referenced_ids.update(
            (
                await session.scalars(
                    select(WashStation.car_wash_id)
                    .join(EquipmentCommand, EquipmentCommand.station_id == WashStation.id)
                    .where(WashStation.car_wash_id.in_(candidate_ids))
                )
            ).all()
        )
        referenced_ids.update(
            (
                await session.scalars(
                    select(WashStation.car_wash_id)
                    .join(WashSession, WashSession.station_id == WashStation.id)
                    .join(EquipmentCommand, EquipmentCommand.wash_session_id == WashSession.id)
                    .where(WashStation.car_wash_id.in_(candidate_ids))
                )
            ).all()
        )
        referenced_ids.update(
            (
                await session.scalars(
                    select(PaymentProviderAccount.car_wash_id).where(
                        PaymentProviderAccount.car_wash_id.in_(candidate_ids)
                    )
                )
            ).all()
        )
        safe_ids = [wash_id for wash_id in candidate_ids if wash_id not in referenced_ids]
        deactivated = 0
        if apply and safe_ids:
            result = await session.execute(
                update(CarWash)
                .where(CarWash.id.in_(safe_ids), CarWash.is_active.is_(True))
                .values(is_active=False)
            )
            await session.commit()
            deactivated = int(result.rowcount or 0)
        return ArchiveResult(
            candidates=len(candidate_ids),
            referenced=len(referenced_ids),
            safe_to_deactivate=len(safe_ids),
            deactivated=deactivated,
        )


async def main(*, apply: bool) -> None:
    if get_settings().env not in {AppEnvironment.DEVELOPMENT, AppEnvironment.TEST}:
        raise RuntimeError("Generated wash archival is allowed only in development/test")
    result = await archive_generated_washes(apply=apply)
    mode = "applied" if apply else "dry-run"
    print(f"Generated wash archival ({mode}):")
    print(f"- candidates: {result.candidates}")
    print(f"- referenced and preserved: {result.referenced}")
    print(f"- safe to deactivate: {result.safe_to_deactivate}")
    print(f"- deactivated: {result.deactivated}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        action="store_true",
        help="deactivate only proven unreferenced generated rows",
    )
    args = parser.parse_args()
    asyncio.run(main(apply=args.apply))
