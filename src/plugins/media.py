import html
import logging

from pyrogram import Client, filters
from pyrogram.enums import ButtonStyle
from pyrogram.errors import FloodWait
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from src.utils import texts
from src.utils.conversation import ConversationCancelled
from src.utils.encode import BATCH_PREFIX, FILE_PREFIX, encode_payload
from src.utils.files import media_file_id
from src.utils.shortener import shorten_link
from src.utils.telegram import call_with_flood_retry

logger = logging.getLogger(__name__)


async def _link_buttons(
    client: Client, db, user_id: int, payload: str
) -> InlineKeyboardMarkup:
    username = getattr(client, "bot_username", None)
    if not username and client.me is not None:
        username = client.me.username
    if not username:
        raise RuntimeError("Bot username unavailable")
    bot_link = f"https://t.me/{username}?start={payload}"
    buttons = [
        [InlineKeyboardButton("Bot Link", style=ButtonStyle.PRIMARY, url=bot_link)]
    ]
    data = await db.get_tool(user_id)
    if data and data.get("api_url") and data.get("api_key"):
        try:
            short = await shorten_link(data["api_url"], data["api_key"], bot_link)
        except ValueError:
            logger.exception("Shortener failed, falling back to bot link")
        else:
            buttons.append(
                [
                    InlineKeyboardButton(
                        "Shortener Link", style=ButtonStyle.LINK, url=short
                    )
                ]
            )
    buttons.append([InlineKeyboardButton("Copy Link", copy_text=bot_link)])
    return InlineKeyboardMarkup(buttons)


@Client.on_message(
    (
        filters.document
        | filters.video
        | filters.photo
        | filters.animation
        | filters.audio
        | filters.forwarded
    )
    & filters.private
)
async def watcher(client: Client, message) -> None:
    user_id = message.from_user.id
    db = client.db
    data = await db.get_tool(user_id)
    if not data or not data.get("channel_id"):
        await message.reply_text(texts.NO_CHANNEL_TEXT)
        return
    status = await message.reply_text("<i>Processing...\nGenerating Link...</i>")
    try:
        file_id = media_file_id(message)
        if not file_id:
            await status.edit_text("This media type is not supported!")
            return
        post = await call_with_flood_retry(
            lambda: client.send_cached_media(
                chat_id=data["channel_id"], file_id=file_id, caption="waiting...."
            )
        )
        payload = FILE_PREFIX + encode_payload(user_id, post.id)
        buttons = await _link_buttons(client, db, user_id, payload)
        await post.edit_caption(
            message.caption or "",
            caption_entities=message.caption_entities,
            reply_markup=buttons,
        )
        await status.edit_text(texts.POST_TEXT, reply_markup=buttons)
    except FloodWait as exc:
        logger.warning("Store media flood wait exhausted")
        await status.edit_text(
            f"Telegram rate limit. Please try again in {exc.value}s."
        )
    except Exception as exc:
        logger.exception("Failed to store media")
        await status.edit_text(f"<b>Error</b>: {html.escape(str(exc))}")


def _message_id_from_link(text: str) -> int:
    return int(text.strip().rstrip("/").split("/")[-1])


@Client.on_message(filters.command("batch") & filters.private)
async def batch(client: Client, message) -> None:
    user_id = message.from_user.id
    db = client.db
    data = await db.get_tool(user_id)
    if not data or not data.get("channel_id"):
        await message.reply_text(texts.NO_CHANNEL_TEXT)
        return
    conversations = client.conversations
    try:
        start_reply = await conversations.ask(
            client,
            message.chat.id,
            user_id,
            "<b>Send me the link from where you want to start the batch.</b>",
        )
    except ConversationCancelled:
        return
    except FloodWait as exc:
        await message.reply_text(
            f"Telegram rate limit. Please try again in {exc.value}s."
        )
        return
    if start_reply is None:
        await message.reply_text(
            "<b>You took too long to respond. Please try again.</b>"
        )
        return
    try:
        end_reply = await conversations.ask(
            client,
            message.chat.id,
            user_id,
            "<b>Send me the link from where you want to end the batch.</b>",
        )
    except ConversationCancelled:
        return
    except FloodWait as exc:
        await message.reply_text(
            f"Telegram rate limit. Please try again in {exc.value}s."
        )
        return
    if end_reply is None:
        await message.reply_text(
            "<b>You took too long to respond. Please try again.</b>"
        )
        return
    try:
        start_id = _message_id_from_link(start_reply.text or "")
        last_id = _message_id_from_link(end_reply.text or "")
    except ValueError:
        await message.reply_text("<b>Invalid link. Please try again.</b>")
        return
    payload = BATCH_PREFIX + encode_payload(user_id, start_id, last_id)
    try:
        buttons = await _link_buttons(client, db, user_id, payload)
    except Exception:
        logger.exception("Failed to generate batch link")
        await message.reply_text(
            "<b>Error</b> while generating the link. Please try again later."
        )
        return
    await message.reply_text(texts.POST_TEXT, reply_markup=buttons)
