# Grox Discord Bot

Simple Discord bot built with **discord.py 2.x** that provides two slash commands and a health‑check HTTP endpoint.

## Features
| Feature | Description |
|---------|-------------|
| `/hello` | Replies with “Привіт! Бот працює”. |
| `/ping`  | Returns the current bot latency in milliseconds. |
| Health endpoint | `GET /` – returns JSON `{"status":"ok","discord_ready":true/false}`. |
| No database | All state is kept in memory. |

## Prerequisites
- Python 3.9 or newer
- A Discord Bot token (create a bot in the Discord Developer Portal)

## Setup

1. **Clone the repository**  
   ```bash
   git clone <repository-url>
   cd <repository-directory>
   ```

2. **Create a virtual environment and install dependencies**  
   ```bash
   python -m venv venv
   source venv/bin/activate   # Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. **Configure environment variables**  

   - `DISCORD_TOKEN` – your bot token.  
   - `PORT` – (optional) port for the health HTTP server (default **8000**).  

   Example (Linux/macOS):
   ```bash
   export DISCORD_TOKEN=YOUR_BOT_TOKEN
   export PORT=8000   # optional
   ```

   Example (Windows PowerShell):
   ```powershell
   $env:DISCORD_TOKEN="YOUR_BOT_TOKEN"
   $env:PORT="8000"   # optional
   ```

4. **Run the bot**  
   ```bash
   python main.py
   ```

   You should see logs indicating that the bot has logged in and that the health server is listening.

5. **Test the bot**

   - In a Discord server where the bot is invited, type `/hello` or `/ping`.
   - Access the health endpoint in a browser or with `curl`:
     ```bash
     curl http://localhost:8000/
     ```

## Notes
- The bot reads **only** the `DISCORD_TOKEN` from the environment; it never logs or prints the token.
- If `DISCORD_TOKEN` is missing, the application exits with a clear error message.
- No additional commands or external services are used, fulfilling the client’s specifications.

## License
MIT – feel free to modify and use as needed.