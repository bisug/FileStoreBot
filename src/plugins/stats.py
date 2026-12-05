import logging
import statistics
import sys
import time

import pymongo
import pyrogram
from pymongo.errors import PyMongoError
from pyrogram import Client, filters, raw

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


def _format_ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f}ms"


async def _telegram_latency_ms(client: Client) -> float | None:
    samples: list[float] = []
    for _ in range(5):
        started = time.perf_counter_ns()
        try:
            await client.invoke(
                raw.functions.Ping(ping_id=time.perf_counter_ns() % (2**31))
            )
        except Exception:
            logger.debug("Telegram ping sample failed", exc_info=True)
            continue
        samples.append((time.perf_counter_ns() - started) / 1_000_000)
    return float(statistics.median(samples)) if samples else None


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
    me = getattr(client, "me", None) or await client.get_me()
    telegram_ms = await _telegram_latency_ms(client)
    try:
        db_ms: float | None = await client.db.latency_ms()
    except RuntimeError:
        db_ms = None
    try:
        users: int | None = await client.db.count_users()
    except PyMongoError:
        logger.exception("Failed to count users")
        users = None
    await message.reply_text(
        f"<b>Stats of</b> {me.mention}:\n\n"
        f"<b>Telegram Ping:</b> <code>{_format_ms(telegram_ms)}</code>\n"
        f"<b>DB Ping:</b> <code>{_format_ms(db_ms)}</code>\n"
        f"<b>Bot ID:</b> <code>{me.id}</code>\n"
        f"<b>Total Users:</b> <code>{users if users is not None else 'n/a'}</code>\n"
        f"<b>Uptime:</b> <code>{_uptime()}</code>\n"
        f"<b>Python:</b> <code>{sys.version.split()[0]}</code>\n"
        f"<b>PyMongo:</b> <code>{pymongo.version}</code>\n"
        f"<b>Kurigram:</b> <code>{pyrogram.__version__}</code>"
    )
