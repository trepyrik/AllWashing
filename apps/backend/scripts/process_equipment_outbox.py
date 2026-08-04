import asyncio

from app.core.database import SessionFactory
from app.integrations.equipment.factory import get_equipment_provider
from app.integrations.payment_provider.factory import get_payment_provider
from app.modules.equipment.processor import process_available_commands


async def main() -> None:
    async with SessionFactory() as db:
        count = await process_available_commands(
            db,
            equipment_provider=get_equipment_provider(),
            payment_provider=get_payment_provider(),
        )
    print(f"Processed {count} equipment command(s)")


if __name__ == "__main__":
    asyncio.run(main())
