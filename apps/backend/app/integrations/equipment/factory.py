from functools import lru_cache

from app.core.config import get_settings
from app.integrations.equipment.base import EquipmentProvider
from app.integrations.equipment.fake import FakeEquipmentProvider


@lru_cache
def get_equipment_provider() -> EquipmentProvider:
    if get_settings().equipment_provider == "fake":
        return FakeEquipmentProvider()
    raise RuntimeError(f"Unsupported equipment provider: {get_settings().equipment_provider}")
