import asyncio
import logging
from collections.abc import Awaitable, Callable

from pyrogram.errors import FloodWait

logger = logging.getLogger(__name__)


async def call_with_flood_retry[T](
    factory: Callable[[], Awaitable[T]], *, retries: int = 1
) -> T:
    attempt = 0
    while True:
        try:
            return await factory()
        except FloodWait as exc:
            if attempt >= retries:
                raise
            attempt += 1
            logger.warning(
                "Telegram flood wait %ss; retrying (%s/%s)",
                exc.value,
                attempt,
                retries,
            )
            await asyncio.sleep(exc.value)
