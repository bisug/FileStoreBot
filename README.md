# File Store Bot

Telegram bot that stores files and videos in a database channel and hands out
shareable deep links. Send a file, get a link. Send a batch range with
`/batch`, get one link for the whole range.

Author: Bisu Ghalan

## Features

- Single-file and batch deep links (`link_`, `batchlink_`)
- Per-user database channel, optional force-subscribe channel, optional
  URL shortener
- Tool Box menu in chat for database / force / shortener settings
- Owner commands: `/broadcast`, `/announce`, `/stats`
- User registry in MongoDB

## Requirements

- Python 3.15
- [`uv`](https://docs.astral.sh/uv/)
- A MongoDB instance (local or Atlas)

## Setup

```bash
git clone <this-repository-url>
cd file-store-bot
uv sync
cp .env.example .env
```

Fill `.env` (all values required except `START_IMG`):

| Variable     | Description                                  |
|--------------|----------------------------------------------|
| `API_ID`     | Telegram API ID from my.telegram.org         |
| `API_HASH`   | Telegram API hash from my.telegram.org       |
| `BOT_TOKEN`  | Bot token from BotFather                     |
| `OWNER_ID`   | Your Telegram user ID (admin commands)       |
| `MONGO_DB`   | MongoDB connection string                    |
| `START_IMG`  | Optional start photo URL; unset sends text only |

Export the variables, then run:

```bash
export $(grep -v '^#' .env | xargs)
uv run python -m src
```

Or use the installed console script: `uv run file-store-bot`.

## Commands

| Command                    | Who   | Description                              |
|----------------------------|-------|------------------------------------------|
| `/start`                   | any   | Welcome message and Tool Box menu        |
| `/start link_<link>`       | any   | Receive the stored file                  |
| `/start batchlink_<link>`  | any   | Receive every file in the batch range    |
| `/batch`                   | any   | Create a batch link from two messages    |
| send video or document     | any   | Store it in your database channel        |
| `/broadcast` (reply)       | owner | Copy a message to all registered users   |
| `/announce` (reply)        | owner | Forward a message to all registered users |
| `/stats`                   | owner | Telegram/DB ping, user count, uptime, versions |

## Project structure

```text
src/
  config.py            environment configuration
  __main__.py          client wiring and entrypoint
  database/
    mongo.py           async PyMongo layer (tools + users)
  plugins/
    start.py           /start and Tool Box callbacks
    media.py           file watcher and /batch
    broadcast.py       /broadcast and /announce
    stats.py           user registry and /stats
  utils/
    encode.py          deep-link payload codec
    files.py           force-sub gate and file delivery
    tools.py           database / force / shortener settings
    shortener.py       URL shortener client (stdlib HTTP)
    conversation.py    ask-and-reply helper
    filters.py         owner-only filter
    texts.py           message templates
tests/
```

## Development

```bash
uv run ruff check --fix .
uv format
uv run pytest
```

## License

MIT. See [LICENSE](LICENSE).
