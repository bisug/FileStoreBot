import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    api_id: int
    api_hash: str
    bot_token: str
    owner_id: int
    mongo_db: str
    start_img: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Config:
        source = os.environ if env is None else env
        required = ("API_ID", "API_HASH", "BOT_TOKEN", "OWNER_ID", "MONGO_DB")
        missing = [name for name in required if not source.get(name)]
        if missing:
            raise ValueError(f"Missing environment variables: {', '.join(missing)}")
        try:
            api_id = int(source["API_ID"])
            owner_id = int(source["OWNER_ID"])
        except ValueError as exc:
            raise ValueError("API_ID and OWNER_ID must be integers") from exc
        return cls(
            api_id=api_id,
            api_hash=source["API_HASH"],
            bot_token=source["BOT_TOKEN"],
            owner_id=owner_id,
            mongo_db=source["MONGO_DB"],
            start_img=source.get("START_IMG") or None,
        )
