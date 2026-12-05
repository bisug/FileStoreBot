import contextlib
import html
import logging

from pyrogram import Client, filters
from pyrogram.enums import ButtonStyle
from pyrogram.errors import FloodWait, MessageNotModified
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from src.utils import texts, tools
from src.utils.encode import BATCH_PREFIX, FILE_PREFIX, decode_payload
from src.utils.files import deliver_batch, deliver_file

logger = logging.getLogger(__name__)

_SET_ACTIONS = frozendict(
    database=tools.add_channel,
    force=tools.add_force_channel,
    shortener=tools.add_shortener,
)
_DELETE_ACTIONS = frozendict(
    database=tools.delete_channel,
    force=tools.delete_force_channel,
    shortener=tools.delete_shortener,
)
_VIEW_ACTIONS = frozendict(
    database=tools.view_channel,
    force=tools.view_force_channel,
    shortener=tools.view_shortener,
)


async def _edit_navigation(query, text: str, markup) -> None:
    with contextlib.suppress(MessageNotModified):
        await query.message.edit_text(text, reply_markup=markup)


async def _answer_safely(query) -> None:
    try:
        await query.answer(
            "Failed to fetch the file. Please try again.", show_alert=True
        )
    except Exception:
        logger.debug("Failed to answer callback query", exc_info=True)


def _self_name(client: Client) -> str:
    name = getattr(client, "bot_name", None) or texts.bot_name(
        getattr(client, "me", None)
    )
    return html.escape(name)


def _home_buttons() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Tool Box", style=ButtonStyle.PRIMARY, callback_data="tools_"
                )
            ]
        ]
    )


def _tools_buttons(data: dict | None) -> InlineKeyboardMarkup:
    def label(name: str, configured: bool) -> str:
        return f"{name} ✓" if configured else f"{name} —"

    data = data or {}
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    label("Database", bool(data.get("channel_id"))),
                    callback_data="database_",
                ),
                InlineKeyboardButton(
                    label("Force", bool(data.get("force_channel"))),
                    callback_data="force_",
                ),
                InlineKeyboardButton(
                    label(
                        "Shortener",
                        bool(data.get("api_url") and data.get("api_key")),
                    ),
                    callback_data="shortener_",
                ),
            ],
            [InlineKeyboardButton("Back", callback_data="home_")],
        ]
    )


def _tool_buttons(name: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"Set {name}",
                    style=ButtonStyle.SUCCESS,
                    callback_data=f"set_{name.lower()}",
                )
            ],
            [
                InlineKeyboardButton(
                    "Remove",
                    style=ButtonStyle.DANGER,
                    callback_data=f"rm_{name.lower()}",
                ),
                InlineKeyboardButton(
                    "View",
                    style=ButtonStyle.PRIMARY,
                    callback_data=f"views_{name.lower()}",
                ),
            ],
            [InlineKeyboardButton("Back", callback_data="tools_")],
        ]
    )


def _confirm_remove_buttons(task: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Confirm Remove",
                    style=ButtonStyle.DANGER,
                    callback_data=f"rmconfirm_{task}",
                )
            ],
            [InlineKeyboardButton("Back", callback_data=f"{task}_")],
        ]
    )


@Client.on_message(filters.command("start") & filters.private)
async def start(client: Client, message) -> None:
    command = message.command or []
    arg = command[1] if len(command) > 1 else ""
    if arg.startswith((FILE_PREFIX, BATCH_PREFIX)):
        prefix = FILE_PREFIX if arg.startswith(FILE_PREFIX) else BATCH_PREFIX
        try:
            parts = decode_payload(arg[len(prefix) :])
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
        except FloodWait as exc:
            await message.reply_text(
                f"Telegram rate limit. Please try again in {exc.value}s."
            )
        except Exception:
            logger.exception("Failed to deliver file from deep link")
            await message.reply_text(
                "<b>Error</b> while fetching the file. Please try again later."
            )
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


@Client.on_message(filters.command("cancel") & filters.private)
async def cancel_conversation(client: Client, message) -> None:
    cancelled = client.conversations.cancel(message.chat.id, message.from_user.id)
    await message.reply_text(
        "Conversation cancelled." if cancelled else "Nothing to cancel."
    )


@Client.on_callback_query()
async def handle_callback(client: Client, query) -> None:
    data = query.data or ""
    db = client.db
    if data == "home_":
        await _edit_navigation(
            query,
            texts.START_TEXT.format(
                name=query.from_user.mention, bot=_self_name(client)
            ),
            _home_buttons(),
        )
    elif data == "tools_":
        tool_data = await db.get_tool(query.from_user.id)
        await _edit_navigation(
            query,
            texts.TOOLS_TEXT.format(bot=_self_name(client)),
            _tools_buttons(tool_data),
        )
    elif data == "database_":
        await _edit_navigation(query, texts.DATABASE_TEXT, _tool_buttons("Database"))
    elif data == "force_":
        await _edit_navigation(query, texts.FORCE_TEXT, _tool_buttons("Force"))
    elif data == "shortener_":
        await _edit_navigation(query, texts.SHORTENER_TEXT, _tool_buttons("Shortener"))
    elif data.startswith("set_"):
        task = data.split("_", 1)[1]
        if task in _SET_ACTIONS:
            await _SET_ACTIONS[task](client, query, db)
    elif data.startswith("rmconfirm_"):
        task = data.split("_", 1)[1]
        if task in _DELETE_ACTIONS:
            await _DELETE_ACTIONS[task](client, query, db)
    elif data.startswith("rm_"):
        task = data.split("_", 1)[1]
        if task in ("database", "force", "shortener"):
            await _edit_navigation(
                query,
                f"<b>Remove your {task} setting?</b>",
                _confirm_remove_buttons(task),
            )
    elif data.startswith("views_"):
        task = data.split("_", 1)[1]
        if task in _VIEW_ACTIONS:
            await _VIEW_ACTIONS[task](client, query, db)
    elif data.startswith("retry_file#"):
        owner_id, file_id = data.split("#", 1)[1].split("_")
        try:
            await deliver_file(
                client,
                db,
                owner_id=int(owner_id),
                file_id=int(file_id),
                sender_id=query.from_user.id,
                sender_name=query.from_user.mention,
                reply_target=query.message,
            )
        except Exception:
            logger.exception("Retry file delivery failed")
            await _answer_safely(query)
    elif data.startswith("retry_batch#"):
        owner_id, start_id, last_id = data.split("#", 1)[1].split("_")
        try:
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
        except Exception:
            logger.exception("Retry batch delivery failed")
            await _answer_safely(query)
    elif data == "close_data":
        try:
            await query.message.delete()
        except Exception:
            logger.exception("Failed to delete message")
