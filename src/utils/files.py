import asyncio
import logging
from typing import TYPE_CHECKING, Any

from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import UserNotParticipant
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from src.utils import texts

if TYPE_CHECKING:
    from pyrogram import Client
    from pyrogram.types import Message

    from src.database.mongo import Database

logger = logging.getLogger(__name__)


def media_file_id(message: Message) -> str | None:
    media = message.video or message.document
    return media.file_id if media is not None else None


async def _force_gate(
    client: Client,
    db: Database,
    owner_id: int,
    sender_id: int,
    sender_name: str,
    reply_target: Message,
    retry_data: str,
) -> bool:
    """Return True when the sender may receive the file."""
    data = await db.get_tool(owner_id)
    force_channel = data.get("force_channel") if data else None
    if not force_channel:
        return True
    try:
        member = await client.get_chat_member(force_channel, sender_id)
    except UserNotParticipant:
        member = None
    except Exception:
        logger.exception("Failed to check force channel membership")
        member = None
    if member is not None and member.status == ChatMemberStatus.BANNED:
        await reply_target.reply_text("Sorry, you are banned from using me.")
        return False
    if member is None:
        invite = await client.create_chat_invite_link(force_channel)
        buttons = InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("Join Update Channel", url=invite.invite_link)],
                [InlineKeyboardButton("Try Again", callback_data=retry_data)],
            ]
        )
        await reply_target.reply_text(
            texts.FORCE_MSG.format(name=sender_name), reply_markup=buttons
        )
        return False
    return True


async def _provider_mention(client: Client, owner_id: int) -> str:
    try:
        user: Any = await client.get_users(owner_id)
    except Exception:
        return "the file provider"
    return user.mention if user is not None else "the file provider"


async def _database_channel(
    client: Client,
    db: Database,
    owner_id: int,
    reply_target: Message,
) -> Any:
    data = await db.get_tool(owner_id)
    channel_id = data.get("channel_id") if data else None
    if channel_id is None:
        provider = await _provider_mention(client, owner_id)
        await reply_target.reply_text(
            f"<i>Please contact {provider}, the file provider. "
            "The database channel may have been deleted or changed, "
            "which is why you cannot access the file.</i>"
        )
    return channel_id


async def deliver_file(
    client: Client,
    db: Database,
    *,
    owner_id: int,
    file_id: int,
    sender_id: int,
    sender_name: str,
    reply_target: Message,
) -> None:
    retry_data = f"retry_file#{owner_id}_{file_id}"
    if not await _force_gate(
        client, db, owner_id, sender_id, sender_name, reply_target, retry_data
    ):
        return
    channel_id = await _database_channel(client, db, owner_id, reply_target)
    if channel_id is None:
        return
    message = await client.get_messages(channel_id, file_id)
    if message is None or isinstance(message, list):
        await reply_target.reply_text(
            "<i>Unsupported media type. Please contact the provider for help.</i>"
        )
        return
    cached_id = media_file_id(message)
    if not cached_id:
        await reply_target.reply_text(
            "<i>Unsupported media type. Please contact the provider for help.</i>"
        )
        return
    await client.send_cached_media(
        chat_id=sender_id,
        file_id=cached_id,
        caption=message.caption or "",
        caption_entities=message.caption_entities,
    )


async def deliver_batch(
    client: Client,
    db: Database,
    *,
    owner_id: int,
    start_id: int,
    last_id: int,
    sender_id: int,
    sender_name: str,
    reply_target: Message,
) -> None:
    retry_data = f"retry_batch#{owner_id}_{start_id}_{last_id}"
    if not await _force_gate(
        client, db, owner_id, sender_id, sender_name, reply_target, retry_data
    ):
        return
    channel_id = await _database_channel(client, db, owner_id, reply_target)
    if channel_id is None:
        return
    for current_id in range(start_id, last_id + 1):
        try:
            message = await client.get_messages(channel_id, current_id)
            if message is None or isinstance(message, list):
                continue
            cached_id = media_file_id(message)
            if not cached_id:
                continue
            await client.send_cached_media(
                chat_id=sender_id,
                file_id=cached_id,
                caption=message.caption or "",
                caption_entities=message.caption_entities,
            )
        except Exception:
            logger.exception("Failed to deliver file %s", current_id)
            continue
        await asyncio.sleep(0.8)
