from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


# Import models so Alembic sees metadata.
from app.modules.car_washes.models import (CarWash, Company, CompanyUser, StationQrCode, TariffPlan, TariffRate, TariffVersion, WashProgram, WashStation)  # noqa: E402,F401
from app.modules.audit.models import AuditLog  # noqa: E402,F401
from app.modules.reservations.models import StationReservation  # noqa: E402,F401
from app.modules.payments.models import PaymentEvent, PaymentTransaction, Refund  # noqa: E402,F401
from app.modules.equipment.models import EquipmentCommand  # noqa: E402,F401
from app.modules.wash_sessions.models import WashSession  # noqa: E402,F401
from app.modules.users.models import User  # noqa: E402,F401
