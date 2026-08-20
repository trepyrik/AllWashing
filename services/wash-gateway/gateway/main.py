import asyncio
import os

from gateway.store import CommandStore


async def main() -> None:
    gateway_id = os.getenv("GATEWAY_ID", "demo-gateway-1")
    interval = int(os.getenv("GATEWAY_POLL_INTERVAL_SECONDS", "5"))
    database_path = os.getenv("GATEWAY_DATABASE_PATH", "/data/gateway.sqlite3")
    CommandStore(database_path)
    print(f"Gateway {gateway_id} started; demo polling interval={interval}s")
    while True:
        # Sprint 5: authenticate and fetch signed equipment commands from backend.
        await asyncio.sleep(interval)


if __name__ == "__main__":
    asyncio.run(main())
