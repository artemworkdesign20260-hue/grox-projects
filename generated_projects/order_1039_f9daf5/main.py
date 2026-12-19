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


guild_commands_copied: set[int] = set()


async def sync_guild_commands(guild: discord.Guild) -> int:
    """Copy global command definitions once, then sync only this guild."""
    if guild.id not in guild_commands_copied:
        tree.copy_global_to(guild=guild)
        guild_commands_copied.add(guild.id)
    synced = await tree.sync(guild=guild)
    return len(synced)


@client.event
async def on_ready():
    """Подія, що спрацьовує після підключення до Discord."""
    global discord_ready, commands_synced
    discord_ready = False
    commands_synced = False
    logger.info(f"Logged in as {client.user} (ID: {client.user.id})")
    # Mark ready only after every joined guild accepts the command sync.
    try:
        synced_total = 0
        for guild in client.guilds:
            synced_total += await sync_guild_commands(guild)
    except Exception:
        logger.exception("Failed to sync guild slash commands; bot remains not ready.")
        return
    commands_synced = True
    discord_ready = True
    logger.info("Guild-scoped slash commands synced successfully: %s", synced_total)


@client.event
async def on_guild_join(guild: discord.Guild):
    """Synchronize this bot's commands immediately after it joins a server."""
    synced_count = await sync_guild_commands(guild)
    logger.info("Synced %s slash commands for new guild %s.", synced_count, guild.id)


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