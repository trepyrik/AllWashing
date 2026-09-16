from functools import lru_cache

from app.core.config import get_settings
from app.integrations.equipment.base import EquipmentProvider
from app.integrations.equipment.fake import FakeEquipmentProvider
from app.integrations.equipment.gateway import GatewayEquipmentProvider


@lru_cache
def get_equipment_provider() -> EquipmentProvider:
    settings = get_settings()
    if settings.equipment_provider == "fake" and (
        not settings.is_deployment_environment
        or (settings.is_staging and settings.staging_allow_fake_equipment)
    ):
        return FakeEquipmentProvider()
    if settings.equipment_provider == "fake":
        raise RuntimeError("Fake equipment provider is forbidden outside development and test")
    if settings.equipment_provider == "gateway":
        token = settings.equipment_gateway_auth_token
        if token is None or not token.get_secret_value():
            raise RuntimeError(
                "Gateway equipment provider requires BACKEND_EQUIPMENT_GATEWAY_AUTH_TOKEN"
            )
        return GatewayEquipmentProvider(
            base_url=str(settings.equipment_gateway_url),
            auth_token=token.get_secret_value(),
            timeout_seconds=settings.equipment_gateway_timeout_seconds,
            connect_timeout_seconds=settings.equipment_gateway_connect_timeout_seconds,
            gateway_id=settings.equipment_gateway_id,
        )
    raise RuntimeError(f"Unsupported equipment provider: {settings.equipment_provider}")
