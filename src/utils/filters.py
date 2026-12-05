from pyrogram import filters


async def _owner_only(_filter, client, message) -> bool:
    owner_id = getattr(client, "owner_id", None)
    return bool(
        owner_id is not None
        and message.from_user is not None
        and message.from_user.id == owner_id
    )


owner_only = filters.create(_owner_only, "OwnerOnlyFilter")
