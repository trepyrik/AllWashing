from functools import lru_cache

from app.core.config import get_settings
from app.integrations.equipment.base import EquipmentProvider
from app.integrations.equipment.fake import FakeEquipmentProvider


@lru_cache
def get_equipment_provider() -> EquipmentProvider:
    settings = get_settings()
    if settings.equipment_provider == "fake" and not settings.is_deployment_environment:
        return FakeEquipmentProvider()
    if settings.equipment_provider == "fake":
        raise RuntimeError("Fake equipment provider is forbidden outside development and test")
    raise RuntimeError(f"Unsupported equipment provider: {settings.equipment_provider}")
