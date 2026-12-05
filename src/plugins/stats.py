import logging
import sys
import time

import pymongo
import pyrogram
from pyrogram import Client, filters

from src.utils.filters import owner_only

logger = logging.getLogger(__name__)
_started_at = time.monotonic()


def _uptime() -> str:
    seconds = int(time.monotonic() - _started_at)
    parts = []
    for value, unit in ((seconds // 604800, "w"), ((seconds // 86400) % 7, "d")):
        if value:
            parts.append(f"{value}{unit}")
    for value, unit in (
        ((seconds // 3600) % 24, "h"),
        ((seconds // 60) % 60, "m"),
        (seconds % 60, "s"),
    ):
        if value:
            parts.append(f"{value}{unit}")
    return ":".join(parts) if parts else "0s"


@Client.on_message(group=10)
async def register_user(client: Client, message) -> None:
    if message.from_user is None:
        return
    try:
        if not await client.db.has_user(message.from_user.id):
            await client.db.add_user(message.from_user.id)
    except Exception:
        logger.debug("Failed to register user", exc_info=True)


@Client.on_message(filters.command("stats") & owner_only)
async def stats(client: Client, message) -> None:
    started = time.perf_counter()
    me = await client.get_me()
    ping_ms = round((time.perf_counter() - started) * 1000)
    users = await client.db.count_users()
    await message.reply_text(
        f"**Stats of** {me.mention}:\n\n"
        f"**Ping:** `{ping_ms}ms`\n"
        f"**Bot ID:** `{me.id}`\n"
        f"**Total Users:** `{users}`\n"
        f"**Uptime:** `{_uptime()}`\n"
        f"**Python:** `{sys.version.split()[0]}`\n"
        f"**PyMongo:** `{pymongo.version}`\n"
        f"**Kurigram:** `{pyrogram.__version__}`"
    )
