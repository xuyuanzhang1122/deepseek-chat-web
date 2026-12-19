from typing import Any

import redis.asyncio as aioredis

from app.core.config import settings

_redis_client: Any | None = None


def get_redis_client() -> Any:
    """Return the shared async Redis client, initializing lazily if needed."""
    global _redis_client
    if _redis_client is None:
        _redis_client = aioredis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis_client


def set_redis_client(client: Any | None) -> None:
    """Override the global Redis client (e.g. with fakeredis in tests)."""
    global _redis_client
    _redis_client = client


async def close_redis_client() -> None:
    """Close the global Redis client on shutdown."""
    global _redis_client
    if _redis_client is not None:
        aclose = getattr(_redis_client, "aclose", None)
        if aclose is not None:
            await aclose()
        else:
            await _redis_client.close()
        _redis_client = None


async def get_redis() -> Any:
    """FastAPI dependency returning the async Redis client."""
    return get_redis_client()
