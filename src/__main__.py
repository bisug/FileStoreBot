import asyncio
import logging
import signal
from pathlib import Path

import uvloop
lazy from pyrogram import Client, enums, filters
lazy from pyrogram.handlers import MessageHandler

from src.config import Config
lazy from src.database.mongo import Database
lazy from src.utils.conversation import ConversationManager
lazy from src.utils.texts import bot_name

logger = logging.getLogger(__name__)


def create_app(config: Config) -> tuple[Client, Database]:
    plugins_dir = (Path(__file__).resolve().parent / "plugins").resolve()
    loader_dir = Path("src/plugins").resolve()
    if loader_dir != plugins_dir:
        raise RuntimeError(
            "Cannot locate plugins directory from the current working "
            f"directory (resolved to {loader_dir}). Run from the repository root."
        )
    app = Client(
        "src",
        api_id=config.api_id,
        api_hash=config.api_hash,
        bot_token=config.bot_token,
        parse_mode=enums.ParseMode.HTML,
        plugins={"root": "src.plugins"},
    )
    database = Database(config.mongo_db)
    conversations = ConversationManager()
    app.db = database
    app.owner_id = config.owner_id
    app.start_img = config.start_img
    app.conversations = conversations
    app.add_handler(
        MessageHandler(conversations.handle, filters.private & filters.text),
        group=1,
    )
    return app, database


async def amain() -> None:
    config = Config.from_env()
    app, database = create_app(config)
    conversations = app.conversations
    shutdown = asyncio.Event()
    task = asyncio.current_task()

    def on_signal() -> None:
        if shutdown.is_set():
            logger.warning("Second signal received, forcing shutdown")
            if task is not None:
                task.cancel()
        else:
            logger.info("Shutdown signal received")
            shutdown.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, on_signal)
        except NotImplementedError, RuntimeError:
            logger.warning("Signal handler for %s not available", sig.name)

    try:
        await database.ping()
        await app.start()
        me = await app.get_me()
        app.bot_id = me.id
        app.bot_username = me.username
        app.bot_name = bot_name(me)
        logger.info("Deployed as %s (@%s, id=%s)", app.bot_name, me.username, me.id)
        await shutdown.wait()
    except asyncio.CancelledError:
        if task is not None and task.cancelling():
            task.uncancel()
        logger.info("Shutdown forced")
    finally:
        conversations.cancel_all()
        if app.is_started:
            try:
                await asyncio.wait_for(app.stop(), 30)
            except TimeoutError:
                logger.warning("Timed out stopping Telegram client")
        try:
            await asyncio.wait_for(database.close(), 10)
        except TimeoutError:
            logger.warning("Timed out closing MongoDB client")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        uvloop.run(amain())
    except KeyboardInterrupt:
        logger.info("Interrupted")
    except Exception as exc:
        logger.exception("Fatal startup error")
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
