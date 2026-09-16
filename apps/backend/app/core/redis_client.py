import asyncio
from typing import cast
from weakref import WeakKeyDictionary

from redis.asyncio import Redis

from app.core.config import get_settings

_clients: WeakKeyDictionary[asyncio.AbstractEventLoop, Redis] = WeakKeyDictionary()


def get_redis() -> Redis:
    """Return a client owned by the current event loop.

    Redis asyncio connections cannot safely cross event loops. Production uses one
    loop, while integration tests may host the ASGI app in more than one.
    """
    loop = asyncio.get_running_loop()
    client = _clients.get(loop)
    if client is None:
        settings = get_settings()
        client = cast(
            Redis,
            Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=settings.redis_connect_timeout_seconds,
                socket_timeout=settings.redis_socket_timeout_seconds,
                health_check_interval=30,
            ),
        )
        _clients[loop] = client
    return client


async def provide_redis() -> Redis:
    """FastAPI dependency kept async so loop ownership is resolved in-loop."""
    return get_redis()


async def close_redis() -> None:
    loop = asyncio.get_running_loop()
    client = _clients.pop(loop, None)
    if client is not None:
        await client.aclose()
