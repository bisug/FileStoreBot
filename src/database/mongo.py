from typing import Any

from pymongo import AsyncMongoClient

ToolDoc = dict[str, Any]


class Database:
    def __init__(self, uri: str) -> None:
        self._client: AsyncMongoClient = AsyncMongoClient(uri)
        self._tools = self._client["src"]["tools"]
        self._users = self._client["src"]["users"]

    async def close(self) -> None:
        await self._client.close()

    async def get_tool(self, user_id: int) -> ToolDoc | None:
        return await self._tools.find_one({"_id": user_id})

    async def set_channel(self, user_id: int, channel_id: int | str) -> None:
        await self._set_tool(user_id, "channel_id", channel_id)

    async def set_force_channel(self, user_id: int, channel_id: int | str) -> None:
        await self._set_tool(user_id, "force_channel", channel_id)

    async def set_shortener(self, user_id: int, api_url: str, api_key: str) -> None:
        await self._tools.update_one(
            {"_id": user_id},
            {"$set": {"api_url": api_url, "api_key": api_key}},
            upsert=True,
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
        await self._users.update_one(
            {"_id": user_id}, {"$setOnInsert": {"user": user_id}}, upsert=True
        )

    async def has_user(self, user_id: int) -> bool:
        return await self._users.find_one({"_id": user_id}) is not None

    async def get_user_ids(self) -> list[int]:
        return [
            int(doc["user"])
            async for doc in self._users.find({}, {"user": 1, "_id": 0})
        ]

    async def count_users(self) -> int:
        return int(await self._users.count_documents({}))

    async def _set_tool(self, user_id: int, field: str, value: Any) -> None:
        await self._tools.update_one(
            {"_id": user_id}, {"$set": {field: value}}, upsert=True
        )

    async def _unset_tool(self, user_id: int, field: str) -> None:
        await self._tools.update_one({"_id": user_id}, {"$unset": {field: ""}})
