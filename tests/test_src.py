import asyncio
import os
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.config import Config
from src.database.mongo import Database
from src.utils import shortener
from src.utils.conversation import ConversationManager
from src.utils.encode import (
    BATCH_PREFIX,
    FILE_PREFIX,
    decode_payload,
    encode_payload,
    parse_start_param,
)
from src.utils.tools import parse_chat_id

GOOD_ENV = {
    "API_ID": "123",
    "API_HASH": "hash",
    "BOT_TOKEN": "token",
    "OWNER_ID": "42",
    "MONGO_DB": "mongodb://localhost:27017",
}


def test_encode_round_trip():
    payload = encode_payload(123, 456, 789)
    assert "=" not in payload
    assert decode_payload(payload) == ("123", "456", "789")


def test_parse_start_param():
    payload = encode_payload(7, 8)
    assert parse_start_param(f"/start {FILE_PREFIX}{payload}") == (
        FILE_PREFIX,
        ("7", "8"),
    )
    payload = encode_payload(7, 8, 9)
    assert parse_start_param(f"/start {BATCH_PREFIX}{payload}") == (
        BATCH_PREFIX,
        ("7", "8", "9"),
    )
    assert parse_start_param("/start hello") is None


def test_config_from_env():
    config = Config.from_env(GOOD_ENV)
    assert config.api_id == 123
    assert config.owner_id == 42
    assert config.start_img is None
    with_img = Config.from_env({**GOOD_ENV, "START_IMG": "https://example.com/s.jpg"})
    assert with_img.start_img == "https://example.com/s.jpg"


def test_config_missing_and_invalid():
    with pytest.raises(ValueError, match="Missing environment variables"):
        Config.from_env({})
    with pytest.raises(ValueError, match="integers"):
        Config.from_env({**GOOD_ENV, "API_ID": "nope"})


def test_parse_chat_id():
    assert parse_chat_id("-100123") == -100123
    assert parse_chat_id(" @channel ") == "@channel"


def test_shorten_link(monkeypatch):
    seen = {}

    def fake_get_json(url):
        seen["url"] = url
        return {"status": "success", "shortenedUrl": "https://short.example/abc"}

    monkeypatch.setattr(shortener, "_get_json", fake_get_json)
    result = asyncio.run(
        shortener.shorten_link("https://api.example/api?", "key", "http://t.me/bot?x=1")
    )
    assert result == "https://short.example/abc"
    assert "api=key" in seen["url"]
    assert "https%3A%2F%2Ft.me%2Fbot%3Fx%3D1" in seen["url"]


def test_shorten_link_failure(monkeypatch):
    monkeypatch.setattr(
        shortener, "_get_json", lambda url: {"status": "error", "message": "bad key"}
    )
    with pytest.raises(ValueError, match="bad key"):
        asyncio.run(
            shortener.shorten_link("https://api.example/api", "k", "https://t.me/b")
        )


class FakeCollection:
    def __init__(self):
        self.calls = []
        self.docs = []
        self.fail_upserts = 0

    async def update_one(self, filter_, update, upsert=False):
        from pymongo.errors import DuplicateKeyError

        self.calls.append((filter_, update, upsert))
        if upsert and self.fail_upserts:
            self.fail_upserts -= 1
            raise DuplicateKeyError("E11000 duplicate key")

    async def find_one(self, filter_):
        return None

    async def count_documents(self, filter_):
        return 0

    async def find(self, filter_, projection=None):
        for doc in self.docs:
            yield doc


def _database_with_fakes():
    db = Database.__new__(Database)
    db._tools = FakeCollection()
    db._users = FakeCollection()
    return db


def test_database_upserts():
    db = _database_with_fakes()
    asyncio.run(db.set_channel(1, -100))
    asyncio.run(db.set_shortener(1, "https://api.example", "key"))
    asyncio.run(db.add_user(2))
    assert db._tools.calls[0][1] == {"$set": {"channel_id": -100}}
    assert db._tools.calls[0][2] is True
    assert db._tools.calls[1][1] == {
        "$set": {"api_url": "https://api.example", "api_key": "key"}
    }
    assert db._users.calls[0][1] == {"$setOnInsert": {"user": 2}}


def test_database_upsert_retries_on_duplicate_key():
    db = _database_with_fakes()
    db._tools.fail_upserts = 1
    asyncio.run(db.set_channel(1, -100))
    assert len(db._tools.calls) == 2


def test_database_iter_user_ids():
    db = _database_with_fakes()
    db._users.docs = [{"user": 7}, {"user": 8}]

    async def run():
        return [uid async for uid in db.iter_user_ids()]

    assert asyncio.run(run()) == [7, 8]


class FakeAdmin:
    def __init__(self, error=None):
        self._error = error

    async def command(self, name):
        if self._error is not None:
            raise self._error
        return {"ok": 1}


def test_database_ping():
    from pymongo.errors import PyMongoError

    db = _database_with_fakes()
    db._client = SimpleNamespace(admin=FakeAdmin())
    asyncio.run(db.ping())

    db._client = SimpleNamespace(admin=FakeAdmin(PyMongoError("down")))
    with pytest.raises(RuntimeError, match="Cannot connect to MongoDB"):
        asyncio.run(db.ping())
    with pytest.raises(RuntimeError, match="Cannot connect to MongoDB"):
        asyncio.run(db.latency_ms())


def test_database_latency_ms_is_median_of_samples():
    db = _database_with_fakes()
    calls = []

    class TimingAdmin:
        async def command(self, name):
            calls.append(name)
            return {"ok": 1}

    db._client = SimpleNamespace(admin=TimingAdmin())
    result = asyncio.run(db.latency_ms(samples=3))
    assert calls == ["ping"] * 3
    assert result >= 0


def test_database_remove_unsets():
    db = _database_with_fakes()
    asyncio.run(db.remove_channel(1))
    assert db._tools.calls[0][1] == {"$unset": {"channel_id": ""}}


class FakeClient:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text):
        self.sent.append((chat_id, text))


def _fake_message(text, user_id=5, chat_id=9):
    return SimpleNamespace(
        text=text,
        from_user=SimpleNamespace(id=user_id),
        chat=SimpleNamespace(id=chat_id),
    )


def test_conversation_ask_resolves_on_reply():
    async def run():
        manager = ConversationManager()
        client = FakeClient()
        task = asyncio.create_task(manager.ask(client, 9, 5, "Link?"))
        await asyncio.sleep(0)
        assert client.sent == [(9, "Link?")]
        await manager.handle(client, _fake_message("https://t.me/c/1/2"))
        message = await task
        assert message.text == "https://t.me/c/1/2"

    asyncio.run(run())


def test_conversation_ask_times_out():
    async def run():
        manager = ConversationManager()
        result = await manager.ask(FakeClient(), 9, 5, "Link?", timeout_seconds=0.01)
        assert result is None
        assert manager._pending == {}

    asyncio.run(run())


def test_conversation_second_ask_replaces_first():
    from src.utils.conversation import ConversationCancelled

    async def run():
        manager = ConversationManager()
        client = FakeClient()
        first = asyncio.create_task(manager.ask(client, 9, 5, "First?"))
        await asyncio.sleep(0)
        second = asyncio.create_task(manager.ask(client, 9, 5, "Second?"))
        await asyncio.sleep(0)
        with pytest.raises(ConversationCancelled):
            await first
        await manager.handle(client, _fake_message("answer"))
        message = await second
        assert message.text == "answer"
        assert manager._pending == {}

    asyncio.run(run())


def test_conversation_cancel_all():
    from src.utils.conversation import ConversationCancelled

    async def run():
        manager = ConversationManager()
        task = asyncio.create_task(manager.ask(FakeClient(), 9, 5, "Link?"))
        await asyncio.sleep(0)
        manager.cancel_all()
        with pytest.raises(ConversationCancelled):
            await task
        assert manager._pending == {}

    asyncio.run(run())


def test_conversation_cancel_by_key():
    from src.utils.conversation import ConversationCancelled

    async def run():
        manager = ConversationManager()
        task = asyncio.create_task(manager.ask(FakeClient(), 9, 5, "Link?"))
        await asyncio.sleep(0)
        assert manager.cancel(9, 6) is False
        assert manager.cancel(9, 5) is True
        with pytest.raises(ConversationCancelled):
            await task
        assert manager.cancel(9, 5) is False

    asyncio.run(run())


def test_add_channel_saves_nothing_when_cancelled():
    from src.utils.conversation import ConversationCancelled
    from src.utils.tools import add_channel

    class FakeConversations:
        async def ask(self, *args):
            raise ConversationCancelled

    class FakeDB:
        def __init__(self):
            self.calls = []

        async def set_channel(self, user_id, channel_id):
            self.calls.append(channel_id)

    async def run():
        replies = []

        class FakeMsg:
            chat = SimpleNamespace(id=9)

            async def reply_text(self, text):
                replies.append(text)

        query = SimpleNamespace(message=FakeMsg(), from_user=SimpleNamespace(id=5))
        client = SimpleNamespace(conversations=FakeConversations())
        db = FakeDB()
        await add_channel(client, query, db)
        assert db.calls == []
        assert replies == []

    asyncio.run(run())


def test_conversation_ignores_commands_and_other_users():
    async def run():
        manager = ConversationManager()
        client = FakeClient()
        task = asyncio.create_task(manager.ask(client, 9, 5, "Link?"))
        await asyncio.sleep(0)
        await manager.handle(client, _fake_message("/start"))
        await manager.handle(client, _fake_message("hi", user_id=6))
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())


class FakeStartMessage:
    def __init__(self):
        self.text = "/start"
        self.from_user = SimpleNamespace(
            id=5, first_name="Ada", mention="<a href='x'>Ada</a>"
        )
        self.photos = []
        self.texts = []

    async def reply_photo(self, photo, caption=None, reply_markup=None):
        self.photos.append((photo, caption))

    async def reply_text(self, text, reply_markup=None):
        self.texts.append(text)


def test_start_sends_text_without_start_img():
    from src.plugins.start import start

    async def run():
        message = FakeStartMessage()
        await start(SimpleNamespace(start_img=None), message)
        assert message.photos == []
        assert message.texts and "Ada" in message.texts[0]

    asyncio.run(run())


def test_start_sends_photo_with_start_img():
    from src.plugins.start import start

    async def run():
        message = FakeStartMessage()
        client = SimpleNamespace(start_img="https://example.com/s.jpg")
        await start(client, message)
        assert message.texts == []
        assert message.photos[0][0] == "https://example.com/s.jpg"

    asyncio.run(run())


def test_create_app_attaches_state():
    from src.__main__ import create_app

    config = Config.from_env({**GOOD_ENV, "START_IMG": "https://example.com/s.jpg"})
    app, db = create_app(config)
    try:
        assert app.owner_id == 42
        assert app.start_img == "https://example.com/s.jpg"
        assert app.db is db
        assert hasattr(app.conversations, "ask")
    finally:
        asyncio.run(db.close())


def test_create_app_rejects_wrong_cwd(tmp_path, monkeypatch):
    from src.__main__ import create_app

    config = Config.from_env(GOOD_ENV)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match="repository root"):
        create_app(config)


def test_amain_graceful_shutdown_on_signal(monkeypatch):
    from src import __main__ as entry

    for key, value in GOOD_ENV.items():
        monkeypatch.setenv(key, value)
    calls = []

    class FakeApp:
        is_started = False

        def __init__(self):
            self.conversations = ConversationManager()

        async def start(self):
            self.is_started = True

        async def stop(self):
            calls.append("stop")
            self.is_started = False

        async def get_me(self):
            return SimpleNamespace(
                username="storebot", first_name="Store", last_name="Bot", id=99
            )

    class FakeDB:
        async def ping(self):
            calls.append("ping")

        async def close(self):
            calls.append("close")

    fake_app = FakeApp()
    monkeypatch.setattr(entry, "create_app", lambda config: (fake_app, FakeDB()))

    async def run():
        task = asyncio.create_task(entry.amain())
        await asyncio.sleep(0.1)
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(task, 5)

    asyncio.run(run())
    assert calls == ["ping", "stop", "close"]
    assert fake_app.bot_id == 99
    assert fake_app.bot_username == "storebot"
    assert fake_app.bot_name == "Store Bot"


def test_main_uses_uvloop(monkeypatch):
    from src import __main__ as entry

    seen = {}

    def fake_run(coro):
        seen["ran"] = True
        coro.close()

    monkeypatch.setattr(entry.uvloop, "run", fake_run)
    entry.main()
    assert seen.get("ran") is True


def test_bot_name_helper():
    from src.utils.texts import bot_name

    assert bot_name(None) == "File Store Bot"
    me = SimpleNamespace(first_name="Store", last_name="Bot")
    assert bot_name(me) == "Store Bot"
    assert bot_name(SimpleNamespace(first_name="Store", last_name=None)) == "Store"


def test_start_uses_bot_self_name():
    from src.plugins.start import start

    async def run():
        message = FakeStartMessage()
        me = SimpleNamespace(first_name="Store", last_name="Bot")
        await start(SimpleNamespace(start_img=None, me=me), message)
        assert "I'm Store Bot," in message.texts[0]

    asyncio.run(run())


def test_start_uses_cached_bot_name():
    from src.plugins.start import start

    async def run():
        message = FakeStartMessage()
        me = SimpleNamespace(first_name="Live", last_name="Name")
        client = SimpleNamespace(start_img=None, me=me, bot_name="Cached Bot")
        await start(client, message)
        assert "I'm Cached Bot," in message.texts[0]

    asyncio.run(run())


def test_link_buttons_use_bot_username():
    from src.plugins.media import _link_buttons

    class FakeDB:
        async def get_tool(self, user_id):
            return None

    async def run():
        cached = SimpleNamespace(
            bot_username="cachedbot", me=SimpleNamespace(username="livebot")
        )
        buttons = await _link_buttons(cached, FakeDB(), 5, "link_x")
        assert (
            buttons.inline_keyboard[0][0].url == "https://t.me/cachedbot?start=link_x"
        )

        live = SimpleNamespace(me=SimpleNamespace(username="livebot"))
        buttons = await _link_buttons(live, FakeDB(), 5, "link_x")
        assert buttons.inline_keyboard[0][0].url == "https://t.me/livebot?start=link_x"

    asyncio.run(run())


def test_stats_reports_telegram_and_db_latency():
    from src.plugins.stats import stats

    class FakeDB:
        async def latency_ms(self):
            return 12.34

        async def count_users(self):
            return 7

    class FakeClient:
        def __init__(self):
            self.me = SimpleNamespace(id=99, mention="@storebot")
            self.db = FakeDB()
            self.pings = 0

        async def get_me(self):
            raise AssertionError("stats must use cached client.me")

        async def invoke(self, query):
            self.pings += 1
            return None

    class FakeMessage:
        def __init__(self):
            self.text = None

        async def reply_text(self, text):
            self.text = text

    async def run():
        client = FakeClient()
        message = FakeMessage()
        await stats(client, message)
        assert client.pings == 5
        assert "<b>Telegram Ping:</b>" in message.text
        assert "<b>DB Ping:</b> <code>12.3ms</code>" in message.text
        assert "<b>Bot ID:</b> <code>99</code>" in message.text
        assert "<b>Total Users:</b> <code>7</code>" in message.text

    asyncio.run(run())


def test_start_escapes_user_and_bot_names():
    from src.plugins.start import start

    async def run():
        message = FakeStartMessage()
        message.from_user.first_name = "<b>Ada</b> & Co"
        me = SimpleNamespace(first_name="A & B", last_name=None)
        await start(SimpleNamespace(start_img=None, me=me), message)
        assert "&lt;b&gt;Ada&lt;/b&gt; &amp; Co" in message.texts[0]
        assert "I'm A &amp; B," in message.texts[0]

    asyncio.run(run())


def test_deliver_file_preserves_caption_entities():
    from src.utils.files import deliver_file

    sent = {}

    class FakeDB:
        async def get_tool(self, user_id):
            return {"channel_id": -100}

    class FakeClient:
        async def get_messages(self, chat_id, message_id):
            return SimpleNamespace(
                video=SimpleNamespace(file_id="FID"),
                document=None,
                caption="cap <b>x</b>",
                caption_entities=["ENT"],
            )

        async def send_cached_media(self, **kwargs):
            sent.update(kwargs)

    class FakeTarget:
        async def reply_text(self, *args, **kwargs):
            raise AssertionError("no reply expected")

    async def run():
        await deliver_file(
            FakeClient(),
            FakeDB(),
            owner_id=1,
            file_id=2,
            sender_id=5,
            sender_name="x",
            reply_target=FakeTarget(),
        )

    asyncio.run(run())
    assert sent["caption"] == "cap <b>x</b>"
    assert sent["caption_entities"] == ["ENT"]


def test_flood_retry_succeeds_after_wait():
    from pyrogram.errors import FloodWait

    from src.utils.telegram import call_with_flood_retry

    calls = []

    async def factory():
        calls.append(1)
        if len(calls) == 1:
            raise FloodWait(0)
        return 42

    assert asyncio.run(call_with_flood_retry(factory)) == 42
    assert len(calls) == 2


def test_flood_retry_exhausted_raises():
    from pyrogram.errors import FloodWait

    from src.utils.telegram import call_with_flood_retry

    calls = []

    async def factory():
        calls.append(1)
        raise FloodWait(0)

    with pytest.raises(FloodWait):
        asyncio.run(call_with_flood_retry(factory))
    assert len(calls) == 2


def test_deliver_file_retries_floodwait_on_get_messages():
    from pyrogram.errors import FloodWait

    from src.utils.files import deliver_file

    state = {"gets": 0, "sent": None}

    class FakeDB:
        async def get_tool(self, user_id):
            return {"channel_id": -100}

    class FakeClient:
        async def get_messages(self, chat_id, message_id):
            state["gets"] += 1
            if state["gets"] == 1:
                raise FloodWait(0)
            return SimpleNamespace(
                video=SimpleNamespace(file_id="FID"),
                document=None,
                caption="cap",
                caption_entities=[],
            )

        async def send_cached_media(self, **kwargs):
            state["sent"] = kwargs

    class FakeTarget:
        async def reply_text(self, *args, **kwargs):
            raise AssertionError("no reply expected")

    async def run():
        await deliver_file(
            FakeClient(),
            FakeDB(),
            owner_id=1,
            file_id=2,
            sender_id=5,
            sender_name="x",
            reply_target=FakeTarget(),
        )

    asyncio.run(run())
    assert state["gets"] == 2
    assert state["sent"]["file_id"] == "FID"


def test_stats_degrades_when_count_users_fails():
    from pymongo.errors import PyMongoError

    from src.plugins.stats import stats

    class FakeDB:
        async def latency_ms(self):
            return 1.0

        async def count_users(self):
            raise PyMongoError("down")

    class FakeClient:
        def __init__(self):
            self.me = SimpleNamespace(id=99, mention="@storebot")
            self.db = FakeDB()

        async def invoke(self, query):
            return None

    class FakeMessage:
        text = None

        async def reply_text(self, text):
            self.text = text

    async def run():
        message = FakeMessage()
        await stats(FakeClient(), message)
        assert "<b>Total Users:</b> <code>n/a</code>" in message.text

    asyncio.run(run())


def test_navigation_ignores_message_not_modified():
    from pyrogram.errors import MessageNotModified

    from src.plugins.start import handle_callback

    class FakeMsg:
        async def edit_text(self, text, reply_markup=None):
            raise MessageNotModified("message is not modified")

    async def run():
        query = SimpleNamespace(
            data="home_",
            from_user=SimpleNamespace(id=5, mention="@ada"),
            message=FakeMsg(),
        )
        client = SimpleNamespace(db=SimpleNamespace(), me=None)
        await handle_callback(client, query)

    asyncio.run(run())


def test_start_deliver_failure_replies_error():
    from src.plugins.start import start
    from src.utils.encode import FILE_PREFIX, encode_payload

    class BadDB:
        async def get_tool(self, user_id):
            raise RuntimeError("db down")

    class FakeMessage:
        def __init__(self):
            self.text = f"/start {FILE_PREFIX}{encode_payload(1, 2)}"
            self.from_user = SimpleNamespace(id=5, first_name="Ada", mention="@ada")
            self.texts = []

        async def reply_text(self, text, reply_markup=None):
            self.texts.append(text)

    async def run():
        message = FakeMessage()
        client = SimpleNamespace(db=BadDB(), me=None, start_img=None)
        await start(client, message)
        assert any("while fetching the file" in t for t in message.texts)

    asyncio.run(run())


def test_button_styles():
    from pyrogram.enums import ButtonStyle

    from src.plugins.start import _home_buttons, _tool_buttons

    assert _home_buttons().inline_keyboard[0][0].style == ButtonStyle.PRIMARY
    rows = _tool_buttons("Database").inline_keyboard
    assert rows[0][0].style == ButtonStyle.SUCCESS
    assert rows[1][0].style == ButtonStyle.DANGER
    assert rows[1][1].style == ButtonStyle.PRIMARY


def test_link_button_styles(monkeypatch):
    from pyrogram.enums import ButtonStyle

    from src.plugins import media

    class FakeDB:
        async def get_tool(self, user_id):
            return {"api_url": "https://api.example", "api_key": "k"}

    async def fake_shorten(api_url, api_key, link):
        return "https://short.example/x"

    monkeypatch.setattr(media, "shorten_link", fake_shorten)

    async def run():
        client = SimpleNamespace(bot_username="storebot", me=None)
        buttons = await media._link_buttons(client, FakeDB(), 5, "link_x")
        rows = buttons.inline_keyboard
        assert rows[0][0].style == ButtonStyle.PRIMARY
        assert rows[1][0].style == ButtonStyle.LINK
        assert rows[2][0].text == "Copy Link"
        assert rows[2][0].copy_text.text == "https://t.me/storebot?start=link_x"

    asyncio.run(run())


def test_tools_buttons_show_configuration_state():
    from src.plugins.start import _tools_buttons

    unset = _tools_buttons(None).inline_keyboard[0]
    assert [b.text for b in unset] == ["Database —", "Force —", "Shortener —"]

    configured = _tools_buttons(
        {"channel_id": -100, "api_url": "https://api.example", "api_key": "k"}
    ).inline_keyboard[0]
    assert [b.text for b in configured] == [
        "Database ✓",
        "Force —",
        "Shortener ✓",
    ]


def test_media_file_id_supports_photo_audio_animation():
    from src.utils.files import media_file_id

    photo_msg = SimpleNamespace(
        photo=[SimpleNamespace(file_id="small"), SimpleNamespace(file_id="large")]
    )
    assert media_file_id(photo_msg) == "large"

    audio_msg = SimpleNamespace(
        photo=None,
        video=None,
        document=None,
        animation=None,
        audio=SimpleNamespace(file_id="AUD"),
    )
    assert media_file_id(audio_msg) == "AUD"

    anim_msg = SimpleNamespace(
        photo=[],
        video=None,
        document=None,
        animation=SimpleNamespace(file_id="ANIM"),
        audio=None,
    )
    assert media_file_id(anim_msg) == "ANIM"


def test_remove_requires_confirmation():
    from src.plugins.start import handle_callback

    class FakeMsg:
        def __init__(self):
            self.edits = []

        async def edit_text(self, text, reply_markup=None):
            self.edits.append((text, reply_markup))

    async def run():
        message = FakeMsg()
        query = SimpleNamespace(
            data="rm_database",
            from_user=SimpleNamespace(id=5, mention="@ada"),
            message=message,
        )
        client = SimpleNamespace(db=SimpleNamespace(), me=None)
        await handle_callback(client, query)
        text, markup = message.edits[0]
        assert "Remove your database setting?" in text
        confirm = markup.inline_keyboard[0][0]
        assert confirm.callback_data == "rmconfirm_database"

    asyncio.run(run())


def test_remove_confirm_deletes_setting():
    from src.plugins.start import handle_callback

    class FakeDB:
        def __init__(self):
            self.removed = []

        async def get_tool(self, user_id):
            return {"channel_id": -100}

        async def remove_channel(self, user_id):
            self.removed.append(user_id)

    class FakeMsg:
        async def edit_text(self, text, reply_markup=None):
            raise AssertionError("no edit expected")

    async def run():
        answers = []

        async def answer(text, show_alert=False):
            answers.append(text)

        query = SimpleNamespace(
            data="rmconfirm_database",
            from_user=SimpleNamespace(id=5, mention="@ada"),
            message=FakeMsg(),
            answer=answer,
        )
        db = FakeDB()
        client = SimpleNamespace(db=db, me=None)
        await handle_callback(client, query)
        assert db.removed == [5]
        assert any("removed" in a for a in answers)

    asyncio.run(run())


class _ForceGateTarget:
    def __init__(self):
        self.replies = []

    async def reply_text(self, text, reply_markup=None):
        self.replies.append((text, reply_markup))


def _force_gate_client(member_status=None, member_exc=None, invite_exc=None):
    from pyrogram.enums import ChatMemberStatus

    class FakeClient:
        def __init__(self):
            self.sent = None
            self.invite_url = "https://t.me/+abc123"

        async def get_chat_member(self, chat_id, user_id):
            if member_exc is not None:
                raise member_exc
            return SimpleNamespace(status=member_status or ChatMemberStatus.MEMBER)

        async def create_chat_invite_link(self, chat_id, **kwargs):
            if invite_exc is not None:
                raise invite_exc
            return SimpleNamespace(invite_link=self.invite_url)

        async def get_messages(self, chat_id, message_id):
            return SimpleNamespace(
                video=SimpleNamespace(file_id="FID"),
                document=None,
                caption="cap",
                caption_entities=[],
            )

        async def send_cached_media(self, **kwargs):
            self.sent = kwargs

    return FakeClient()


def _force_gate_db(force_channel):
    class FakeDB:
        async def get_tool(self, user_id):
            return {"channel_id": -100, "force_channel": force_channel}

    return FakeDB()


def test_force_gate_blocks_left_member():
    from pyrogram.enums import ChatMemberStatus

    from src.utils.files import deliver_file

    async def run():
        client = _force_gate_client(member_status=ChatMemberStatus.LEFT)
        target = _ForceGateTarget()
        await deliver_file(
            client,
            _force_gate_db(-200),
            owner_id=1,
            file_id=2,
            sender_id=5,
            sender_name="Ada",
            reply_target=target,
        )
        assert client.sent is None
        text, markup = target.replies[0]
        assert "Hey" in text
        assert markup.inline_keyboard[0][0].url == "https://t.me/+abc123"

    asyncio.run(run())


def test_force_gate_allows_member():
    from pyrogram.enums import ChatMemberStatus

    from src.utils.files import deliver_file

    async def run():
        client = _force_gate_client(member_status=ChatMemberStatus.MEMBER)
        target = _ForceGateTarget()
        await deliver_file(
            client,
            _force_gate_db(-200),
            owner_id=1,
            file_id=2,
            sender_id=5,
            sender_name="Ada",
            reply_target=target,
        )
        assert client.sent is not None
        assert target.replies == []

    asyncio.run(run())


def test_force_gate_falls_back_to_username_link():
    from pyrogram.errors import ChatAdminRequired, UserNotParticipant

    from src.utils.files import deliver_file

    async def run():
        client = _force_gate_client(
            member_exc=UserNotParticipant(),
            invite_exc=ChatAdminRequired(),
        )
        target = _ForceGateTarget()
        await deliver_file(
            client,
            _force_gate_db("@updates"),
            owner_id=1,
            file_id=2,
            sender_id=5,
            sender_name="Ada",
            reply_target=target,
        )
        assert client.sent is None
        _, markup = target.replies[0]
        assert markup.inline_keyboard[0][0].url == "https://t.me/updates"
        assert markup.inline_keyboard[1][0].callback_data == "retry_file#1_2"

    asyncio.run(run())


def test_invite_link_cached_and_recreated_after_expiry():
    from pyrogram.enums import ChatMemberStatus

    from src.utils import files
    from src.utils.files import deliver_file

    async def run():
        files._invite_cache.clear()
        client = _force_gate_client(member_status=ChatMemberStatus.LEFT)
        creates = {"count": 0}

        async def counting_create(chat_id, **kwargs):
            creates["count"] += 1
            assert kwargs["name"] == "File Store Bot force sub"
            assert kwargs["expire_date"] is not None
            return SimpleNamespace(invite_link="https://t.me/+new")

        client.create_chat_invite_link = counting_create
        db = _force_gate_db(-200)

        target1 = _ForceGateTarget()
        await deliver_file(
            client,
            db,
            owner_id=1,
            file_id=2,
            sender_id=5,
            sender_name="Ada",
            reply_target=target1,
        )
        target2 = _ForceGateTarget()
        await deliver_file(
            client,
            db,
            owner_id=1,
            file_id=2,
            sender_id=6,
            sender_name="Bob",
            reply_target=target2,
        )
        assert creates["count"] == 1
        assert target2.replies[0][1].inline_keyboard[0][0].url == ("https://t.me/+new")

        files._invite_cache[str(-200)] = ("https://t.me/+old", 0.0)
        target3 = _ForceGateTarget()
        await deliver_file(
            client,
            db,
            owner_id=1,
            file_id=2,
            sender_id=7,
            sender_name="Cid",
            reply_target=target3,
        )
        assert creates["count"] == 2
        assert target3.replies[0][1].inline_keyboard[0][0].url == ("https://t.me/+new")
        files._invite_cache.clear()

    asyncio.run(run())


def test_entrypoint_defers_heavy_imports():
    code = (
        "import src.__main__, sys; "
        "loaded = [m for m in sys.modules if m.startswith(('pyrogram', 'pymongo'))]; "
        "assert not loaded, loaded"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parent.parent,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr


def test_plugins_register_handlers():
    from pyrogram import Client

    app = Client(
        "testbot",
        api_id=1,
        api_hash="x",
        bot_token="1:x",
        in_memory=True,
        plugins={"root": "src.plugins"},
    )
    app.load_plugins()
    names = {
        handler.callback.__name__
        for handlers in app.dispatcher.groups.values()
        for handler in handlers
    }
    assert names == {
        "start",
        "handle_callback",
        "watcher",
        "batch",
        "broadcast",
        "announce",
        "stats",
        "register_user",
        "cancel_conversation",
    }
