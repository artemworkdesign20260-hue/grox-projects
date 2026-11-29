# Discord Bot with Health‑Check (Python)

A minimal Discord bot built with **discord.py** that provides two slash commands:

* `/hello` – returns a greeting.  
* `/ping` – returns the current latency of the bot.

The project also runs a tiny HTTP health‑check endpoint on `/` that reports whether the Discord client is connected.

---

## Table of Contents
1. [Prerequisites](#prerequisites)  
2. [Installation](#installation)  
3. [Configuration](#configuration)  
4. [Running the Bot](#running-the-bot)  
5. [Health‑Check Endpoint](#health-check-endpoint)  
6. [Troubleshooting](#troubleshooting)  

---

## Prerequisites
- Python **3.10** or newer  
- A Discord Bot token (create one in the Discord Developer Portal)  

---

## Installation
```bash
# Clone the repository (if you have it hosted somewhere)
git clone <repo_url>
cd <repo_folder>

# Optional: create a virtual environment
python -m venv venv
# Linux / macOS
source venv/bin/activate
# Windows
venv\Scripts\activate

# Install required packages
pip install -r requirements.txt
```

---

## Configuration
All secret values are read from environment variables.

| Variable          | Description                                 | Example                              |
|-------------------|---------------------------------------------|--------------------------------------|
| `DISCORD_TOKEN`   | Discord bot token (required)                | `export DISCORD_TOKEN=ABC123...`     |
| `PORT`            | Port for the health‑check HTTP server (optional, default **8000**) | `export PORT=8080` |

### Setting environment variables
**Linux / macOS**
```bash
export DISCORD_TOKEN=YOUR_BOT_TOKEN
export PORT=8000   # optional
```

**Windows (cmd)**
```cmd
set DISCORD_TOKEN=YOUR_BOT_TOKEN
set PORT=8000      :: optional
```

Replace `YOUR_BOT_TOKEN` with the token you obtained from the Discord Developer Portal.

---

## Running the Bot
```bash
python main.py
```

When the script starts you should see output similar to:
```
Health server listening on http://0.0.0.0:8000
Logged in as BotName#1234 (ID: 123456789012345678)
Synced 2 slash commands.
```

The bot will now be online and ready to respond to the slash commands on any server where it has been invited with the `applications.commands` and `Send Messages` permissions.

---

## Health‑Check Endpoint
The application also runs a small HTTP server that listens on the port defined by `PORT` (default **8000**).

- **URL:** `http://<host>:<PORT>/`  
- **Method:** `GET`  
- **Response:** JSON  

```json
{
  "status": "ok",
  "discord_ready": true   // becomes true after the bot successfully connects
}
```

You can use this endpoint in monitoring tools (e.g., Kubernetes liveness probes) to verify that the bot is up and connected to Discord.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `RuntimeError: Environment variable DISCORD_TOKEN is not set` | Token not provided | Set `DISCORD_TOKEN` in the environment before running the script |
| Bot appears offline after start | Missing `applications.commands` permission or bot not invited correctly | Invite the bot with a URL that includes the `applications.commands` scope |
| Health endpoint always returns `"discord_ready": false` | Bot hasn't finished connecting yet or crashed early | Check console logs for errors; ensure the token is valid and the bot has required intents |
| `ImportError: cannot import name 'app_commands'` | Using an outdated `discord.py` version | Ensure `discord.py>=2.3.0` is installed (`pip install -r requirements.txt`) |

---

## Notes
- No database or external services are used.  
- The project follows the exact requirements: only the two slash commands are implemented, and all secrets are sourced from environment variables.  
- The HTTP server runs **in the same asyncio event loop** as the Discord client, so `python main.py` is the only command needed to start everything.