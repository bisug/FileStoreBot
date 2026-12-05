import asyncio
from typing import TYPE_CHECKING

from src.utils.telegram import call_with_flood_retry

if TYPE_CHECKING:
    from pyrogram import Client
    from pyrogram.types import Message


class ConversationCancelled(Exception):
    """Raised in ask() when the pending conversation is cancelled."""


class ConversationManager:
    """One pending reply per (chat, user), resolved by handle()."""

    def __init__(self) -> None:
        self._pending: dict[tuple[int, int], asyncio.Future[Message]] = {}

    async def ask(
        self,
        client: Client,
        chat_id: int,
        user_id: int,
        prompt: str,
        timeout_seconds: float = 60,
    ) -> Message | None:
        key = (chat_id, user_id)
        future: asyncio.Future[Message] = asyncio.get_running_loop().create_future()
        previous = self._pending.get(key)
        if previous is not None and not previous.done():
            previous.cancel()
        self._pending[key] = future
        task = asyncio.current_task()
        try:
            await call_with_flood_retry(lambda: client.send_message(chat_id, prompt))
            return await asyncio.wait_for(future, timeout_seconds)
        except TimeoutError:
            return None
        except asyncio.CancelledError:
            if future.cancelled() and task is not None and task.cancelling() == 0:
                raise ConversationCancelled from None
            raise
        finally:
            if self._pending.get(key) is future:
                del self._pending[key]

    def cancel(self, chat_id: int, user_id: int) -> bool:
        future = self._pending.get((chat_id, user_id))
        if future is None or future.done():
            return False
        future.cancel()
        return True

    def cancel_all(self) -> None:
        for future in self._pending.values():
            if not future.done():
                future.cancel()
        self._pending.clear()

    async def handle(self, client: Client, message: Message) -> None:
        text = message.text or ""
        if not text or text.startswith("/") or message.from_user is None:
            return
        future = self._pending.get((message.chat.id, message.from_user.id))
        if future is not None and not future.done():
            future.set_result(message)
