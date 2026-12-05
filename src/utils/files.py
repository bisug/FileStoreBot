import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from pyrogram.enums import ButtonStyle, ChatMemberStatus
from pyrogram.errors import (
    ChatAdminRequired,
    FloodWait,
    MessageIdInvalid,
    UserNotParticipant,
)
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from src.utils import texts
from src.utils.telegram import call_with_flood_retry

if TYPE_CHECKING:
    from pyrogram import Client
    from pyrogram.types import Message

    from src.database.mongo import Database

logger = logging.getLogger(__name__)

_INVITE_TTL_SECONDS = 600
_invite_cache: dict[str, tuple[str, float]] = {}


def media_file_id(message: Message) -> str | None:
    photo = getattr(message, "photo", None)
    if photo:
        return photo[-1].file_id
    media = (
        getattr(message, "video", None)
        or getattr(message, "document", None)
        or getattr(message, "animation", None)
        or getattr(message, "audio", None)
    )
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
    except ChatAdminRequired:
        logger.exception(
            "Bot cannot check membership in force channel %s (needs admin)",
            force_channel,
        )
        member = None
    except Exception:
        logger.exception("Failed to check force channel membership")
        member = None
    if member is not None and member.status == ChatMemberStatus.BANNED:
        await reply_target.reply_text("Sorry, you are banned from using me.")
        return False
    joined = member is not None and member.status in {
        ChatMemberStatus.OWNER,
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.MEMBER,
        ChatMemberStatus.RESTRICTED,
    }
    if joined:
        return True
    join_url = await _invite_url(client, force_channel)
    rows = []
    if join_url:
        rows.append(
            [
                InlineKeyboardButton(
                    "Join Update Channel",
                    style=ButtonStyle.PRIMARY,
                    url=join_url,
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                "Try Again",
                style=ButtonStyle.SUCCESS,
                callback_data=retry_data,
            )
        ]
    )
    await reply_target.reply_text(
        texts.FORCE_MSG.format(name=sender_name),
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return False


async def _invite_url(client: Client, force_channel: Any) -> str | None:
    key = str(force_channel)
    now = time.monotonic()
    cached = _invite_cache.get(key)
    if cached is not None and cached[1] > now:
        return cached[0]
    try:
        invite = await call_with_flood_retry(
            lambda: client.create_chat_invite_link(
                force_channel,
                name="File Store Bot force sub",
                expire_date=datetime.now(UTC) + timedelta(seconds=_INVITE_TTL_SECONDS),
            )
        )
    except Exception:
        logger.exception("Failed to create force channel invite link")
        invite = None
    if invite is not None and invite.invite_link:
        # Concurrent cache misses may create two links; the last cached wins.
        _invite_cache[key] = (invite.invite_link, now + _INVITE_TTL_SECONDS)
        return invite.invite_link
    if isinstance(force_channel, str) and force_channel.startswith("@"):
        return f"https://t.me/{force_channel[1:]}"
    return None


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
    try:
        message = await call_with_flood_retry(
            lambda: client.get_messages(channel_id, file_id)
        )
    except FloodWait as exc:
        await reply_target.reply_text(
            f"Telegram rate limit. Please try again in {exc.value}s."
        )
        return
    except MessageIdInvalid:
        message = None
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
    try:
        await call_with_flood_retry(
            lambda: client.send_cached_media(
                chat_id=sender_id,
                file_id=cached_id,
                caption=message.caption or "",
                caption_entities=message.caption_entities,
            )
        )
    except FloodWait as exc:
        await reply_target.reply_text(
            f"Telegram rate limit. Please try again in {exc.value}s."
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
            message = await call_with_flood_retry(
                lambda cid=current_id: client.get_messages(channel_id, cid)
            )
            if message is None or isinstance(message, list):
                continue
            cached_id = media_file_id(message)
            if not cached_id:
                continue
            await call_with_flood_retry(
                lambda cached=cached_id, msg=message: client.send_cached_media(
                    chat_id=sender_id,
                    file_id=cached,
                    caption=msg.caption or "",
                    caption_entities=msg.caption_entities,
                )
            )
        except FloodWait:
            logger.warning("Batch flood wait exhausted at file %s", current_id)
            continue
        except Exception:
            logger.exception("Failed to deliver file %s", current_id)
            continue
        await asyncio.sleep(0.8)
