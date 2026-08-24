import asyncio
from uuid import uuid4

from sqlalchemy import select

from app.core.database import SessionFactory
from app.integrations.equipment.fake import FakeEquipmentProvider
from app.integrations.payment_provider.fake import FakePaymentProvider, sign_fake_webhook
from app.modules.car_washes.models import CarWash, StationQrCode, StationStatus, WashStation
from app.modules.equipment.models import EquipmentCommand
from app.modules.equipment.processor import process_next_command
from app.modules.payment_accounts.credentials import get_payment_credential_resolver
from app.modules.payments.models import (
    PaymentProviderOperation,
    PaymentProviderOperationType,
    PaymentTransaction,
)
from app.modules.payments.provider_operations import PaymentSettlementProcessor
from app.modules.payments.schemas import PaymentCreate
from app.modules.payments.service import create_payment
from app.modules.payments.webhook_service import process_webhook
from app.modules.reservations.models import StationReservation
from app.modules.reservations.service import cleanup_expired, create_reservation
from app.modules.users.models import User
from app.modules.wash_sessions.models import WashSession
from scripts.seed_demo import main as seed_demo


async def main() -> None:
    await seed_demo()
    provider = FakePaymentProvider()
    async with SessionFactory() as db:
        await cleanup_expired(db)
        wash = await db.scalar(select(CarWash).where(CarWash.name == "AllWashing Demo Riverside"))
        if wash is None:
            raise RuntimeError("Demo car wash could not be created")
        station = await db.scalar(
            select(WashStation)
            .where(
                WashStation.car_wash_id == wash.id,
                WashStation.status == StationStatus.AVAILABLE,
            )
            .order_by(WashStation.number)
            .limit(1)
        )
        if station is None:
            raise RuntimeError(
                "No available demo station; reset the demo after finishing its session"
            )
        qr = await db.scalar(
            select(StationQrCode).where(
                StationQrCode.station_id == station.id,
                StationQrCode.is_active.is_(True),
            )
        )
        qr_token = qr.public_token if qr else "not issued"
        user = await db.scalar(select(User).where(User.phone == "+375290000003"))
        if user is None:
            user = User(phone="+375290000003")
            db.add(user)
        await db.commit()

        reservation = await create_reservation(db, station_id=station.id, user_id=user.id)
        payment_response = await create_payment(
            db,
            user=user,
            payload=PaymentCreate(
                reservation_id=reservation.reservation_id,
                amount_minor=1000,
                payment_method="fake",
            ),
            idempotency_key=f"demo-{uuid4()}",
            provider=provider,
        )
        payment = await db.get(PaymentTransaction, payment_response.payment_id)
        assert payment is not None
        payload = {
            "event_id": str(uuid4()),
            "provider_payment_id": payment.provider_payment_id,
            "event_type": "authorization.succeeded",
            "amount_minor": payment.card_amount_minor,
            "currency": payment.currency,
        }
        raw, signature = sign_fake_webhook(payload)
        await db.rollback()
        await process_webhook(db, provider=provider, raw_body=raw, signature=signature)
        command_id = await db.scalar(
            select(EquipmentCommand.id)
            .join(WashSession, WashSession.id == EquipmentCommand.wash_session_id)
            .where(WashSession.payment_id == payment.id)
        )
        if command_id is None:
            raise RuntimeError("START_SESSION command was not queued")
        await db.rollback()
        await process_next_command(
            db,
            equipment_provider=FakeEquipmentProvider(),
            command_id=command_id,
        )
        operation = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.payment_id == payment.id,
                PaymentProviderOperation.operation_type == PaymentProviderOperationType.CAPTURE,
            )
        )
        if operation is None:
            raise RuntimeError("Wash capture operation was not queued")
        operation_id = operation.id
        await db.rollback()
        await PaymentSettlementProcessor(
            db,
            credential_resolver=get_payment_credential_resolver(),
            operation_id=operation_id,
        ).process_next()
        await db.refresh(payment)
        session = await db.scalar(select(WashSession).where(WashSession.payment_id == payment.id))
        assert session is not None
        stored_reservation = await db.get(StationReservation, reservation.reservation_id)
        assert stored_reservation is not None

        print(f"QR token: {qr_token}")
        print(f"Reservation: {reservation.reservation_id} ({stored_reservation.status.value})")
        print(f"Payment: {payment.id} ({payment.status.value})")
        print(f"Wash session: {session.id} ({session.status.value})")


if __name__ == "__main__":
    asyncio.run(main())
