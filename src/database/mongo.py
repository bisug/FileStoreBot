import asyncio
import statistics
import time
from collections.abc import AsyncIterator
from typing import Any

from pymongo import AsyncMongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

ToolDoc = dict[str, Any]


class Database:
    def __init__(self, uri: str) -> None:
        self._client: AsyncMongoClient = AsyncMongoClient(
            uri,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
        )
        self._tools = self._client["src"]["tools"]
        self._users = self._client["src"]["users"]

    async def ping(self, timeout_seconds: float = 5) -> None:
        await self._ping_once(timeout_seconds)

    async def latency_ms(self, samples: int = 3) -> float:
        values = [await self._ping_once(5) for _ in range(samples)]
        return float(statistics.median(values))

    async def _ping_once(self, timeout_seconds: float) -> float:
        started = time.perf_counter_ns()
        try:
            await asyncio.wait_for(self._client.admin.command("ping"), timeout_seconds)
        except (TimeoutError, PyMongoError) as exc:
            raise RuntimeError(f"Cannot connect to MongoDB: {exc}") from exc
        return (time.perf_counter_ns() - started) / 1_000_000

    async def close(self) -> None:
        await self._client.close()

    async def get_tool(self, user_id: int) -> ToolDoc | None:
        return await self._tools.find_one({"_id": user_id})

    async def set_channel(self, user_id: int, channel_id: int | str) -> None:
        await self._set_tool(user_id, "channel_id", channel_id)

    async def set_force_channel(self, user_id: int, channel_id: int | str) -> None:
        await self._set_tool(user_id, "force_channel", channel_id)

    async def set_shortener(self, user_id: int, api_url: str, api_key: str) -> None:
        await self._upsert(
            self._tools,
            user_id,
            {"$set": {"api_url": api_url, "api_key": api_key}},
        )

    async def remove_channel(self, user_id: int) -> None:
        await self._unset_tool(user_id, "channel_id")

    async def remove_force_channel(self, user_id: int) -> None:
        await self._unset_tool(user_id, "force_channel")

    async def remove_shortener(self, user_id: int) -> None:
        await self._tools.update_one(
            {"_id": user_id}, {"$unset": {"api_url": "", "api_key": ""}}
        )

    async def add_user(self, user_id: int) -> None:
        await self._upsert(self._users, user_id, {"$setOnInsert": {"user": user_id}})

    async def has_user(self, user_id: int) -> bool:
        return await self._users.find_one({"_id": user_id}) is not None

    async def iter_user_ids(self) -> AsyncIterator[int]:
        async for doc in self._users.find({}, {"user": 1, "_id": 0}):
            yield int(doc["user"])

    async def count_users(self) -> int:
        return int(await self._users.count_documents({}))

    async def _set_tool(self, user_id: int, field: str, value: Any) -> None:
        await self._upsert(self._tools, user_id, {"$set": {field: value}})

    async def _unset_tool(self, user_id: int, field: str) -> None:
        await self._tools.update_one({"_id": user_id}, {"$unset": {field: ""}})

    async def _upsert(self, collection, user_id: int, update: dict) -> None:
        try:
            await collection.update_one({"_id": user_id}, update, upsert=True)
        except DuplicateKeyError:
            # Concurrent upsert created the document first; apply ours now.
            await collection.update_one({"_id": user_id}, update, upsert=True)
