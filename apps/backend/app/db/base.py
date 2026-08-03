from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


# Import models so Alembic sees metadata.
from app.modules.car_washes.models import (CarWash, Company, CompanyUser, StationQrCode, TariffPlan, TariffRate, TariffVersion, WashProgram, WashStation)  # noqa: E402,F401
from app.modules.users.models import User  # noqa: E402,F401
