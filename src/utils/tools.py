import html
from typing import TYPE_CHECKING

from pyrogram.errors import FloodWait

from src.utils.conversation import ConversationCancelled

if TYPE_CHECKING:
    from pyrogram import Client
    from pyrogram.types import CallbackQuery

    from src.database.mongo import Database


def parse_chat_id(text: str) -> int | str:
    value = text.strip()
    return int(value) if value.lstrip("-").isdigit() else value


async def _ask_text(client: Client, query: CallbackQuery, prompt: str) -> str | None:
    # "" means the user cancelled with /cancel; callers must not save it.
    conversations = client.conversations  # type: ignore[attr-defined]
    try:
        message = await conversations.ask(
            client, query.message.chat.id, query.from_user.id, prompt
        )
    except ConversationCancelled:
        return ""
    except FloodWait as exc:
        await query.message.reply_text(
            f"Telegram rate limit. Please try again in {exc.value}s."
        )
        return ""
    return message.text if message is not None else None


async def _no_response(query: CallbackQuery) -> None:
    await query.message.reply_text(
        "<b>You took too long to respond. Please try again.</b>"
    )


async def add_channel(client: Client, query: CallbackQuery, db: Database) -> None:
    text = await _ask_text(
        client,
        query,
        "<i>Give me your channel ID that you will use as a database.</i>",
    )
    if text is None:
        await _no_response(query)
        return
    if not text:
        return
    await db.set_channel(query.from_user.id, parse_chat_id(text))
    await query.message.reply_text(
        "<b>Successfully set your channel ID as a database "
        "where your media will be stored.</b>"
    )


async def delete_channel(client: Client, query: CallbackQuery, db: Database) -> None:
    data = await db.get_tool(query.from_user.id)
    if data and data.get("channel_id"):
        await db.remove_channel(query.from_user.id)
        await query.answer(
            "Successfully removed your channel ID as a database.", show_alert=True
        )
    else:
        await query.answer("You haven't set any channel ID!", show_alert=True)


async def view_channel(client: Client, query: CallbackQuery, db: Database) -> None:
    data = await db.get_tool(query.from_user.id)
    if data and data.get("channel_id"):
        await query.message.reply_text(
            "<b>Here is your channel ID. "
            "All your data will be stored in this channel.</b>"
            f"\n\n• <code>{html.escape(str(data['channel_id']))}</code>"
        )
    else:
        await query.answer("You haven't set any channel ID!", show_alert=True)


async def add_force_channel(client: Client, query: CallbackQuery, db: Database) -> None:
    text = await _ask_text(
        client,
        query,
        "<i>Give me your channel ID that you will use as a force channel.</i>",
    )
    if text is None:
        await _no_response(query)
        return
    if not text:
        return
    await db.set_force_channel(query.from_user.id, parse_chat_id(text))
    await query.message.reply_text(
        "<b>Successfully set your force channel ID, where users will be "
        "required to join before they can use the bot.</b>"
    )


async def delete_force_channel(
    client: Client, query: CallbackQuery, db: Database
) -> None:
    data = await db.get_tool(query.from_user.id)
    if data and data.get("force_channel"):
        await db.remove_force_channel(query.from_user.id)
        await query.answer(
            "Successfully removed your force channel ID.", show_alert=True
        )
    else:
        await query.answer("You haven't set any force channel ID!", show_alert=True)


async def view_force_channel(
    client: Client, query: CallbackQuery, db: Database
) -> None:
    data = await db.get_tool(query.from_user.id)
    if data and data.get("force_channel"):
        await query.message.reply_text(
            "<b>Here is your force channel ID, where users will be required "
            f"to join before they can use the bot.</b>"
            f"\n\n• <code>{html.escape(str(data['force_channel']))}</code>"
        )
    else:
        await query.answer("You haven't set any force channel ID!", show_alert=True)


async def add_shortener(client: Client, query: CallbackQuery, db: Database) -> None:
    api_url = await _ask_text(
        client,
        query,
        "<b>Send me your shortener api url</b>\n<b>Example</b>: <code>https://example.com/api?</code>",
    )
    if api_url is None:
        await _no_response(query)
        return
    if not api_url:
        return
    api_key = await _ask_text(
        client,
        query,
        "<b>Now send me your shortener api key</b>\n"
        "<b>Example</b>: <code>818290dbdf8330715f3537ccdaddd064c5dc5530</code>",
    )
    if api_key is None:
        await _no_response(query)
        return
    if not api_key:
        return
    await db.set_shortener(query.from_user.id, api_url.strip(), api_key.strip())
    await query.message.reply_text(
        "<b>Successfully set your shortener url and key.</b>"
    )


async def delete_shortener(client: Client, query: CallbackQuery, db: Database) -> None:
    data = await db.get_tool(query.from_user.id)
    if data and data.get("api_url") and data.get("api_key"):
        await db.remove_shortener(query.from_user.id)
        await query.answer(
            "Successfully removed your shortener url and key.", show_alert=True
        )
    else:
        await query.answer(
            "You haven't set any shortener url and key!", show_alert=True
        )


async def view_shortener(client: Client, query: CallbackQuery, db: Database) -> None:
    data = await db.get_tool(query.from_user.id)
    if data and data.get("api_url") and data.get("api_key"):
        await query.message.reply_text(
            f"<b>Here is your shortener url and key:</b>\n\n"
            f"<b>Api Url</b>: <code>{html.escape(str(data['api_url']))}</code>\n"
            f"<b>Api Key</b>: <code>{html.escape(str(data['api_key']))}</code>"
        )
    else:
        await query.answer(
            "You haven't set any shortener url and key!", show_alert=True
        )
