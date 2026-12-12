import os
import asyncio
import logging

import discord
from discord import app_commands, Intents
from aiohttp import web

# Configure basic logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Global flag indicating Discord connection status
discord_ready: bool = False
commands_synced = False

# ----------------------------------------------------------------------
# Discord Bot Setup
# ----------------------------------------------------------------------
intents = Intents.default()
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)


@tree.command(name="hello", description="Привіт! Бот працює")
async def hello(interaction: discord.Interaction):
    """Slash command /hello – відповідає простим повідомленням."""
    await interaction.response.send_message("Привіт! Бот працює")


@tree.command(name="ping", description="Показати затримку бота")
async def ping(interaction: discord.Interaction):
    """Slash command /ping – повертає latency в мілісекундах."""
    latency_ms = round(client.latency * 1000, 2)
    await interaction.response.send_message(f"Pong! Latency: {latency_ms} ms")


@client.event
async def on_ready():
    """Подія, що спрацьовує після підключення до Discord."""
    global discord_ready, commands_synced
    discord_ready = False
    logger.info("Logged in as %s (ID: %s)", client.user, client.user.id)

    # Avoid repeating the application-wide sync after a successful reconnect.
    if not commands_synced:
        for attempt in range(1, 4):
            try:
                await tree.sync()
                commands_synced = True
                logger.info("Slash commands synced successfully.")
                break
            except discord.HTTPException as error:
                status = getattr(error, "status", None)
                if status not in (408, 429, 500, 502, 503, 504) or attempt == 3:
                    logger.exception(
                        "Slash command sync failed (HTTP %s); bot remains not ready.",
                        status,
                    )
                    return
                retry_after = getattr(error, "retry_after", None)
                try:
                    delay = min(15.0, max(1.0, float(retry_after)))
                except (TypeError, ValueError):
                    delay = float(2 ** (attempt - 1))
                logger.warning(
                    "Temporary slash command sync error; retry %s/3 in %.1fs.",
                    attempt + 1,
                    delay,
                )
                await asyncio.sleep(delay)
            except Exception:
                logger.exception("Unexpected slash command sync failure; bot remains not ready.")
                return

    if not commands_synced:
        return
    discord_ready = True
    logger.info("Discord is ready.")


@client.event
async def on_disconnect():
    """Never report readiness while the Gateway is disconnected."""
    global discord_ready
    discord_ready = False
    logger.warning("Discord Gateway disconnected.")


@client.event
async def on_resumed():
    """Restore readiness only if initial command sync completed."""
    global discord_ready
    discord_ready = commands_synced
    logger.info("Discord Gateway session resumed; commands_synced=%s", commands_synced)


# ----------------------------------------------------------------------
# Health HTTP Server
# ----------------------------------------------------------------------
async def health_handler(request):
    """Health‑check endpoint, повертає статус бота."""
    return web.json_response(
        {
            "status": "ok",
            "discord_ready": discord_ready,
            "bot_id": client.user.id if client.user else None,
            "guild_count": len(client.guilds),
        }
    )


async def start_health_server():
    """Запускає HTTP сервер на порті з environment variable PORT."""
    port = int(os.getenv("PORT", "8000"))
    app = web.Application()
    app.router.add_get("/", health_handler)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info(f"Health server listening on http://0.0.0.0:{port}/")
    return runner  # Return runner for graceful shutdown if needed


# ----------------------------------------------------------------------
# Main entry point
# ----------------------------------------------------------------------
async def main():
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        logger.error("Environment variable DISCORD_TOKEN is not set. Exiting.")
        return

    # Start health server
    health_runner = await start_health_server()

    # Start Discord bot (this runs until the program is stopped)
    try:
        await client.start(token)
    finally:
        # Clean up HTTP server on shutdown
        await health_runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Shutting down gracefully...")