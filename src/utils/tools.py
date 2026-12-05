from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pyrogram import Client
    from pyrogram.types import CallbackQuery

    from src.database.mongo import Database


def parse_chat_id(text: str) -> int | str:
    value = text.strip()
    return int(value) if value.lstrip("-").isdigit() else value


async def _ask_text(client: Client, query: CallbackQuery, prompt: str) -> str | None:
    conversations = client.conversations  # type: ignore[attr-defined]
    message = await conversations.ask(
        client, query.message.chat.id, query.from_user.id, prompt
    )
    return message.text if message is not None else None


async def _no_response(query: CallbackQuery) -> None:
    await query.message.reply_text(
        "**You took too long to respond. Please try again.**"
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
    await db.set_channel(query.from_user.id, parse_chat_id(text))
    await query.message.reply_text(
        "**Successfully set your channel ID as a database "
        "where your media will be stored.**"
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
            "**Here is your channel ID. All your data will be stored in this channel.**"
            f"\n\n• `{data['channel_id']}`"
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
    await db.set_force_channel(query.from_user.id, parse_chat_id(text))
    await query.message.reply_text(
        "**Successfully set your force channel ID, where users will be "
        "required to join before they can use the bot.**"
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
            "**Here is your force channel ID, where users will be required "
            f"to join before they can use the bot.**\n\n• `{data['force_channel']}`"
        )
    else:
        await query.answer("You haven't set any force channel ID!", show_alert=True)


async def add_shortener(client: Client, query: CallbackQuery, db: Database) -> None:
    api_url = await _ask_text(
        client,
        query,
        "**Send me your shortener api url**\n**Example**: `https://example.com/api?`",
    )
    if api_url is None:
        await _no_response(query)
        return
    api_key = await _ask_text(
        client,
        query,
        "**Now send me your shortener api key**\n"
        "**Example**: `818290dbdf8330715f3537ccdaddd064c5dc5530`",
    )
    if api_key is None:
        await _no_response(query)
        return
    await db.set_shortener(query.from_user.id, api_url.strip(), api_key.strip())
    await query.message.reply_text("**Successfully set your shortener url and key.**")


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
            f"**Here is your shortener url and key:**\n\n"
            f"**Api Url**: `{data['api_url']}`\n**Api Key**: `{data['api_key']}`"
        )
    else:
        await query.answer(
            "You haven't set any shortener url and key!", show_alert=True
        )
