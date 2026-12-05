# File Store Bot

Telegram bot that stores your files in a database channel and hands out
shareable deep links. Send a file, get a link. Send a batch range with
`/batch`, get one link for the whole range.

Author: Bisu Ghalan

## Features

- Single-file and batch deep links (`link_`, `batchlink_`) with Bot Link,
  optional Shortener Link, and Copy Link buttons
- Stores videos, documents, photos, animations, and audio
- Per-user database channel, optional force-subscribe channel, optional
  URL shortener
- Tool Box menu showing what is configured (`✓`/`—`), with confirmation
  before removing a setting
- `/cancel` to abort a pending prompt (settings questions, `/batch` links)
- Owner commands: `/broadcast`, `/announce`, `/stats`
- User registry in MongoDB
- Resilient delivery: Telegram flood waits are retried once, then reported
  to the user instead of failing silently

## Requirements

- Python 3.15 (pinned in `.python-version`; `uv sync` handles it)
- [`uv`](https://docs.astral.sh/uv/)
- A MongoDB instance (local or Atlas)
- The bot must be an **admin in your database channel** (to post stored
  files) and in your **force-subscribe channel** (to check membership and
  create invite links), if you use them

## Setup

```bash
git clone https://github.com/bisug/FileStoreBot.git
cd FileStoreBot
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

Export the variables, then run **from the repository root**:

```bash
export $(grep -v '^#' .env | xargs)
uv run python -m src
```

Or use the installed console script: `uv run file-store-bot`.

Startup first pings MongoDB and fails fast with a clear error if it cannot
connect. A session file (`src.session`) is created in the directory you run
from — don't commit it, and don't run two instances with the same session.
`SIGINT`/`SIGTERM` trigger graceful shutdown (conversations cancelled,
Telegram client stopped, MongoDB client closed).

## Deploy on Heroku

Stack `heroku-26`, Python from `.python-version` (3.15, latest patch),
dependencies installed from `uv.lock` by the Python buildpack
(`uv sync --locked --no-default-groups`).

[![Deploy](https://www.herokucdn.com/deploy/button.svg)](https://www.heroku.com/deploy/?template=https://github.com/bisug/FileStoreBot)

One-click deploy uses `app.json`: it prompts for the config variables
above and provisions a single `basic` worker dyno (`Procfile`:
`worker: python -m src`).

Manual deploy:

```bash
heroku create --stack heroku-26
heroku config:set API_ID=... API_HASH=... BOT_TOKEN=... OWNER_ID=... MONGO_DB=...
git push heroku master
heroku ps:scale worker=1
heroku logs --tail
```

Notes:

- Run exactly **one** worker dyno. The Telegram session file lives on the
  ephemeral dyno filesystem and a second dyno would fight over the same
  bot session.
- For MongoDB Atlas, allow `0.0.0.0/0` in Network Access (Heroku dyno IPs
  are dynamic).
- Upgrading an existing app: `heroku stack:set heroku-26`, then push again.
- Dyno restarts send `SIGTERM`; the bot shuts down gracefully.

## Deploy on Render

Blueprint (`render.yaml`) provisions a Python **background worker** —
no HTTP port needed. The Python version comes from `.python-version`
(3.15), dependencies install with `uv sync --locked` from `uv.lock`,
and the worker starts with `uv run python -m src`.

1. In the Render Dashboard, choose **New → Blueprint** and select this
   repository. Render reads `render.yaml` and prompts for the env vars
   (`API_ID`, `API_HASH`, `BOT_TOKEN`, `OWNER_ID`, `MONGO_DB`, optional
   `START_IMG`).
2. Apply the blueprint. Pushes to `master` redeploy automatically.

Manual alternative: create a Background Worker service with runtime
Python, build command `uv sync --locked`, start command
`uv run python -m src`, and the same env vars.

Notes:

- Run exactly **one** instance. The Telegram session file lives on the
  ephemeral instance filesystem and a second instance would fight over
  the same bot session.
- For MongoDB Atlas, allow `0.0.0.0/0` in Network Access (Render IPs
  are dynamic).
- Restarts and deploys send `SIGTERM`; the bot shuts down gracefully.
  Watch stdout via the Render Logs tab.

## How it works

1. In the Tool Box, set a database channel you administer.
2. Send (or forward) a video, document, photo, animation, or audio file.
   The bot copies it into your channel, restores your original caption,
   and replies with shareable link buttons.
3. Anyone opening the link receives the file in chat — after joining your
   force-subscribe channel, if you configured one.
4. `/batch` builds one link for a range of message links in your channel.

## Commands

| Command                    | Who   | Description                              |
|----------------------------|-------|------------------------------------------|
| `/start`                   | any   | Welcome message and Tool Box menu        |
| `/start link_<link>`       | any   | Receive the stored file                  |
| `/start batchlink_<link>`  | any   | Receive every file in the batch range    |
| `/batch`                   | any   | Create a batch link from two message links |
| `/cancel`                  | any   | Cancel a pending prompt                  |
| send media                 | any   | Store video, document, photo, animation, or audio in your database channel |
| `/broadcast` (reply)       | owner | Copy a message to all registered users   |
| `/announce` (reply)        | owner | Forward a message to all registered users |
| `/stats`                   | owner | Telegram/DB median ping, bot ID, user count, uptime, versions |

## Project structure

```text
src/
  config.py            environment configuration
  __main__.py          client wiring, startup/shutdown lifecycle
  database/
    mongo.py           async PyMongo layer (tools + users, ping/latency)
  plugins/
    start.py           /start, /cancel, Tool Box callbacks
    media.py           file watcher, link buttons and /batch
    broadcast.py       /broadcast and /announce
    stats.py           user registry and /stats
  utils/
    encode.py          deep-link payload codec (link_/batchlink_)
    files.py           force-sub gate, invite links, file delivery
    tools.py           database / force / shortener settings
    shortener.py       URL shortener client (stdlib HTTP)
    conversation.py    ask-and-reply helper with cancellation
    telegram.py        FloodWait retry helper
    filters.py         owner-only filter
    texts.py           message templates (HTML)
tests/
```

## Development

```bash
uv run ruff check --fix .
uv format
uv run pytest
```

Python 3.15 features in use: PEP 810 lazy imports in the entrypoint
(Kurigram/PyMongo load only after config validates), `base64` `padded=`
in the payload codec, and `frozendict` action registries.

## Troubleshooting

- **"Missing environment variables"** — the listed variables are unset or
  empty; check your exported environment.
- **"Cannot connect to MongoDB"** — startup ping failed; verify `MONGO_DB`
  is reachable from this machine.
- **"Run from the repository root"** — the plugins directory could not be
  located from the current directory; `cd` into the repo before starting.
- **Force-sub joins fail** — make sure the bot is an admin in the force
  channel so it can check membership and create invite links. Invite links
  are named "File Store Bot force sub" and expire after 10 minutes.

## License

MIT. See [LICENSE](LICENSE).
