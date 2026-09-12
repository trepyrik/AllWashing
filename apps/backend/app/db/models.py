"""Alembic model registry loaded only after the declarative base exists."""

from app.modules.audit.models import AuditLog
from app.modules.car_washes.models import (
    CarWash,
    CatalogSyncRun,
    Company,
    CompanyUser,
    StationQrCode,
    TariffPlan,
    TariffRate,
    TariffVersion,
    WashModerationRequest,
    WashProgram,
    WashStation,
)
from app.modules.equipment.models import EquipmentCommand
from app.modules.payment_accounts.models import PaymentProviderAccount
from app.modules.payment_methods.models import SavedPaymentMethod
from app.modules.payments.models import (
    PaymentEvent,
    PaymentProviderOperation,
    PaymentTransaction,
    Refund,
)
from app.modules.reservations.models import StationReservation
from app.modules.subscriptions.models import (
    SubscriptionOrder,
    SubscriptionPlan,
    SubscriptionPlanCarWash,
    UserSubscription,
)
from app.modules.users.models import User
from app.modules.wash_sessions.models import WashSession, WashSessionTopUp

__all__ = [
    "AuditLog",
    "CarWash",
    "CatalogSyncRun",
    "Company",
    "CompanyUser",
    "WashModerationRequest",
    "EquipmentCommand",
    "PaymentEvent",
    "PaymentProviderOperation",
    "PaymentProviderAccount",
    "SavedPaymentMethod",
    "PaymentTransaction",
    "Refund",
    "StationQrCode",
    "StationReservation",
    "SubscriptionOrder",
    "SubscriptionPlan",
    "SubscriptionPlanCarWash",
    "TariffPlan",
    "TariffRate",
    "TariffVersion",
    "User",
    "UserSubscription",
    "WashProgram",
    "WashSession",
    "WashSessionTopUp",
    "WashStation",
]
