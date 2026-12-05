import asyncio
import logging

from pyrogram import Client, filters, idle
from pyrogram.handlers import MessageHandler

from src.config import Config
from src.database.mongo import Database
from src.utils.conversation import ConversationManager

logger = logging.getLogger(__name__)


def create_app(config: Config) -> tuple[Client, Database]:
    app = Client(
        "src",
        api_id=config.api_id,
        api_hash=config.api_hash,
        bot_token=config.bot_token,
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
    try:
        await app.start()
        me = await app.get_me()
        logger.info("Deployed as @%s", me.username)
        await idle()
    finally:
        if app.is_started:
            await app.stop()
        await database.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.run(amain())


if __name__ == "__main__":
    main()
