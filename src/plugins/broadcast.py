import asyncio
import logging

from pymongo.errors import PyMongoError
from pyrogram import Client, filters
from pyrogram.errors import (
    FloodWait,
    InputUserDeactivated,
    PeerIdInvalid,
    UserIsBlocked,
)

from src.utils.filters import owner_only
from src.utils.telegram import call_with_flood_retry

logger = logging.getLogger(__name__)


async def _send(client: Client, user_id: int, source, forward: bool) -> bool:
    async def send() -> None:
        if forward:
            await source.forward(chat_id=user_id)
        else:
            await source.copy(chat_id=user_id)

    try:
        await call_with_flood_retry(send)
    except FloodWait:
        logger.warning("Broadcast flood wait exhausted for %s", user_id)
        return False
    except InputUserDeactivated, UserIsBlocked, PeerIdInvalid:
        return False
    except Exception:
        logger.exception("Broadcast failed for %s", user_id)
        return False
    return True


async def _broadcast(client: Client, message, *, forward: bool) -> None:
    if message.reply_to_message is None:
        await message.reply_text("Reply to a message to broadcast it.")
        return
    status = await message.reply_text("Started broadcasting!")
    done = 0
    failed = 0
    try:
        async for user_id in client.db.iter_user_ids():
            if await _send(client, user_id, message.reply_to_message, forward):
                done += 1
            else:
                failed += 1
            await asyncio.sleep(0.1)
    except PyMongoError:
        logger.exception("Broadcast stopped on database error")
        try:
            await status.edit_text("<b>Broadcast stopped</b>: database error.")
        except Exception:
            logger.exception("Failed to update broadcast status")
        return
    text = (
        f"<b>Broadcast complete</b>\n\n<b>Sent to</b> <code>{done}</code> <b>users</b>"
        f"\n\n<b>Failed</b> <code>{failed}</code> <b>users</b>"
    )
    try:
        await status.edit_text(text)
    except Exception:
        logger.exception("Failed to update broadcast status")


@Client.on_message(filters.command("broadcast") & owner_only)
async def broadcast(client: Client, message) -> None:
    await _broadcast(client, message, forward=False)


@Client.on_message(filters.command("announce") & owner_only)
async def announce(client: Client, message) -> None:
    await _broadcast(client, message, forward=True)
