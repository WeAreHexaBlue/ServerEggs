# Server Eggs

**Server Eggs** is a Discord bot created by **HexaBlue**.
It lets your community **create and share content** called "**Egg**s".
Use it to **grow your server**, **find new servers**, and **have fun** by *collecting **Egg**s* and *battling your friends*!

[![Version](https://img.shields.io/github/v/tag/WeAreHexaBlue/ServerEggs?sort=semver&label=Version&color=5865f2)]()
[![Ko-fi](https://img.shields.io/badge/Ko--fi-Donate-ff5f5f?logo=kofi)](https://ko-fi.com/hexablue)
[![Support](https://img.shields.io/badge/Support%20Discord-Join-5865f2)](https://discord.gg/G9vfEZGZnT)

# Help us out!

## Donate

Keep **Server Eggs** running! Donate to [**HexaBlue's Ko-fi**](https://ko-fi.com/hexablue)!

## Contribute

View the [**Contribution Guidelines**](./CONTRIBUTING.md) to submit **code** or **translations**!

# Installation

## Install the main instance

To install the main instance of **Server Eggs** in Discord, head to the *App Discovery* page for it: https://discord.com/discovery/applications/886686500845138041

## Run your own instance

Running your own instance of **Server Eggs** will ***NOT*** connect it to the main database. But it can be useful for small projects, like if a content creator wanted to take in submissions from their community and see random ones.

### Architecture note

In **v3.0.0**, the bot does **not** connect to PostgreSQL directly. Instead, it talks over HTTP to the **Server Eggs Website / API** (`eggs_website`, `/api/v1/*`), which owns the PostgreSQL database, Drizzle migrations, media storage and FFmpeg conversion, and optional CSAM scans.

### Prerequisites

- **Git**
- **Python** `>=3.12` (3.14 recommended), optionally with [`uv`](https://docs.astral.sh/uv/)
- A **Discord application** with a Bot token and **Message Content Intent** enabled in the Discord Developer Portal
- A running **Server Eggs Website / API** instance (backed by PostgreSQL)

### Setup steps

1. **Set up and start the Server Eggs Website / API first.**
   - Apply its database migrations with `bun run db:migrate`.
   - Generate a strong random shared `BOT_API_SECRET` and set it in the website's `.env`.
2. **Clone** the repository and enter it.
   ```sh
   git clone https://github.com/WeAreHexaBlue/ServerEggs.git
   cd ServerEggs
   ```
3. **Create a Python virtual environment.**
   - You can name it however you like, but I like the name *"eggvironment"*. Because I'm funny.
   - With `venv`:
     ```sh
     python3 -m venv eggvironment
     ```
   - With `uv`:
     ```sh
     uv venv eggvironment
     ```
4. **Enter the virtual environment.**
   ```sh
   source eggvironment/bin/activate
   ```
   - **Note**: on certain shells (such as `fish`), there are special scripts to enter a venv, and the main one *will not work*.
   - **Note**: if you use `uv sync` below, activation is optional since you can run everything with `uv run`.
5. **Install the dependencies.**
   - With `pip`:
     ```sh
     pip install -r requirements.txt
     ```
   - With `uv` (inside the activated venv):
     ```sh
     uv pip install -r requirements.txt
     ```
   - With `uv` (no activated venv):
     ```sh
     uv sync
     ```
6. **Configure environment variables.**
   - Copy [.env.example](./.env.example) to `.env` in the root of the repository:
     ```sh
     cp .env.example .env
     ```
   - Fill in the variables below:

     | Variable | Required | Description |
     | --- | --- | --- |
     | `DISCORD_TOKEN` | Yes | Bot token from the Discord Developer Portal. |
     | `API_URL` | Yes | Base URL of the Server Eggs website API (default: `http://127.0.0.1:5173`). Non-loopback URLs must use `https://` unless `ALLOW_INSECURE_API_URL=1`. |
     | `BOT_API_SECRET` | Yes | Shared Bearer secret; must match the website's `BOT_API_SECRET`. |
     | `ALLOW_INSECURE_API_URL` | No | Set to `1` only if `API_URL` uses plain `http://` on a non-loopback trusted private network. |
     | `DEVELOPER_GUILD_ID` | No | Guild ID used for `/dev` guild-scoped command sync and global moderator role checks. Note that `/dev` commands are restricted to the Discord application owner (`bot.is_owner()`). |
     | `DEVELOPER_LOG_CHANNEL` | No | Channel ID for startup notices, locale warnings, and error logs. |
     | `MOD_ROLE_ID` | No | Global Egg Moderator role ID inside `DEVELOPER_GUILD_ID`. |
     | `REPORT_CHANNEL` | No | Channel ID where Egg reports are logged. |
     | `USER_SUPPORTER_SKU_ID` | No | Discord User Subscription SKU ID for Supporter perks. |
     | `DEV_SUPPORTER_IDS` | No | Comma-separated Discord user IDs treated as Supporters for local/private-bot testing. |

7. **Start the bot.**
   - If you are hosting your instance on a server, set up an appropriate **systemd unit file**.
   - Otherwise, run it manually:
     ```sh
     python3 main.py
     ```
     With `uv`:
     ```sh
     uv run python main.py
     ```
   - Slash commands sync automatically on startup (`tree.sync()`). If `DEVELOPER_GUILD_ID` is set, dev commands sync to that guild as well.
