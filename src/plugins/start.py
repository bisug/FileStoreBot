import html
import logging

from pyrogram import Client, filters
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from src.utils import texts, tools
from src.utils.encode import FILE_PREFIX, parse_start_param
from src.utils.files import deliver_batch, deliver_file

logger = logging.getLogger(__name__)


def _self_name(client: Client) -> str:
    name = getattr(client, "bot_name", None) or texts.bot_name(
        getattr(client, "me", None)
    )
    return html.escape(name)


def _home_buttons() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Tool Box", callback_data="tools_")]]
    )


def _tools_buttons() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Database", callback_data="database_"),
                InlineKeyboardButton("Force", callback_data="force_"),
                InlineKeyboardButton("Shortener", callback_data="shortener_"),
            ],
            [InlineKeyboardButton("Back", callback_data="home_")],
        ]
    )


def _tool_buttons(name: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(f"Set {name}", callback_data=f"set_{name.lower()}")],
            [
                InlineKeyboardButton("Remove", callback_data=f"rm_{name.lower()}"),
                InlineKeyboardButton("View", callback_data=f"views_{name.lower()}"),
            ],
            [InlineKeyboardButton("Back", callback_data="tools_")],
        ]
    )


@Client.on_message(filters.command("start") & filters.private)
async def start(client: Client, message) -> None:
    parsed = parse_start_param(message.text or "")
    if parsed is not None:
        prefix, parts = parsed
        try:
            if prefix == FILE_PREFIX:
                await deliver_file(
                    client,
                    client.db,
                    owner_id=int(parts[0]),
                    file_id=int(parts[1]),
                    sender_id=message.from_user.id,
                    sender_name=message.from_user.mention,
                    reply_target=message,
                )
            else:
                await deliver_batch(
                    client,
                    client.db,
                    owner_id=int(parts[0]),
                    start_id=int(parts[1]),
                    last_id=int(parts[2]),
                    sender_id=message.from_user.id,
                    sender_name=message.from_user.mention,
                    reply_target=message,
                )
        except ValueError, IndexError:
            await message.reply_text("<b>Invalid link.</b>")
        return
    caption = texts.START_TEXT.format(
        name=html.escape(message.from_user.first_name or ""),
        bot=_self_name(client),
    )
    start_img = getattr(client, "start_img", None)
    if not start_img:
        await message.reply_text(caption, reply_markup=_home_buttons())
        return
    try:
        await message.reply_photo(
            start_img, caption=caption, reply_markup=_home_buttons()
        )
    except Exception:
        logger.exception("Failed to send start photo, falling back to text")
        await message.reply_text(caption, reply_markup=_home_buttons())


@Client.on_callback_query()
async def handle_callback(client: Client, query) -> None:
    data = query.data or ""
    db = client.db
    if data == "home_":
        await query.message.edit_text(
            texts.START_TEXT.format(
                name=query.from_user.mention, bot=_self_name(client)
            ),
            reply_markup=_home_buttons(),
        )
    elif data == "tools_":
        await query.message.edit_text(
            texts.TOOLS_TEXT.format(bot=_self_name(client)),
            reply_markup=_tools_buttons(),
        )
    elif data == "database_":
        await query.message.edit_text(
            texts.DATABASE_TEXT, reply_markup=_tool_buttons("Database")
        )
    elif data == "force_":
        await query.message.edit_text(
            texts.FORCE_TEXT, reply_markup=_tool_buttons("Force")
        )
    elif data == "shortener_":
        await query.message.edit_text(
            texts.SHORTENER_TEXT, reply_markup=_tool_buttons("Shortener")
        )
    elif data.startswith("set_"):
        task = data.split("_", 1)[1]
        actions = {
            "database": tools.add_channel,
            "force": tools.add_force_channel,
            "shortener": tools.add_shortener,
        }
        if task in actions:
            await actions[task](client, query, db)
    elif data.startswith("rm_"):
        task = data.split("_", 1)[1]
        actions = {
            "database": tools.delete_channel,
            "force": tools.delete_force_channel,
            "shortener": tools.delete_shortener,
        }
        if task in actions:
            await actions[task](client, query, db)
    elif data.startswith("views_"):
        task = data.split("_", 1)[1]
        actions = {
            "database": tools.view_channel,
            "force": tools.view_force_channel,
            "shortener": tools.view_shortener,
        }
        if task in actions:
            await actions[task](client, query, db)
    elif data.startswith("retry_file#"):
        owner_id, file_id = data.split("#", 1)[1].split("_")
        await deliver_file(
            client,
            db,
            owner_id=int(owner_id),
            file_id=int(file_id),
            sender_id=query.from_user.id,
            sender_name=query.from_user.mention,
            reply_target=query.message,
        )
    elif data.startswith("retry_batch#"):
        owner_id, start_id, last_id = data.split("#", 1)[1].split("_")
        await deliver_batch(
            client,
            db,
            owner_id=int(owner_id),
            start_id=int(start_id),
            last_id=int(last_id),
            sender_id=query.from_user.id,
            sender_name=query.from_user.mention,
            reply_target=query.message,
        )
    elif data == "close_data":
        try:
            await query.message.delete()
        except Exception:
            logger.exception("Failed to delete message")
