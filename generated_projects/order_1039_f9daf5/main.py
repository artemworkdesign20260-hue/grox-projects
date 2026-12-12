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
SYNCED_GUILD_IDS: set[int] = set()
GUILD_SYNC_LOCKS: dict[int, asyncio.Lock] = {}


def guild_sync_lock(guild_id: int) -> asyncio.Lock:
    return GUILD_SYNC_LOCKS.setdefault(guild_id, asyncio.Lock())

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


async def sync_guild_commands(guild: discord.Guild) -> int:
    """Copy this bot's commands to one guild and retry temporary Discord failures."""
    tree.copy_global_to(guild=guild)
    for attempt in range(3):
        try:
            synced = await tree.sync(guild=guild)
            return len(synced)
        except discord.HTTPException as error:
            status = getattr(error, "status", None)
            if status not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            retry_after = getattr(error, "retry_after", None)
            delay = min(max(float(retry_after or (2 ** attempt)), 0.5), 30.0)
            logger.warning("Temporary Discord sync error (%s); retrying in %.1fs", status, delay)
            await asyncio.sleep(delay)
        except (OSError, asyncio.TimeoutError):
            if attempt == 2:
                raise
            await asyncio.sleep(2 ** attempt)
    raise RuntimeError("Discord command synchronization failed after retries.")


async def sync_and_record_guild(guild: discord.Guild) -> int:
    """Serialize command sync for one guild and update aggregate readiness."""
    global discord_ready, commands_synced
    async with guild_sync_lock(guild.id):
        count = await sync_guild_commands(guild)
        SYNCED_GUILD_IDS.add(guild.id)
        current_guild_ids = {current.id for current in client.guilds}
        commands_synced = current_guild_ids.issubset(SYNCED_GUILD_IDS)
        discord_ready = commands_synced and client.is_ready()
        return count


@client.event
async def on_ready():
    global discord_ready, commands_synced
    discord_ready = False
    commands_synced = False
    SYNCED_GUILD_IDS.clear()
    try:
        # Repeat if guild membership changes while this pass is running.
        while True:
            synced_total = 0
            for guild in list(client.guilds):
                synced_total += await sync_and_record_guild(guild)
            current_guild_ids = {guild.id for guild in client.guilds}
            commands_synced = current_guild_ids.issubset(SYNCED_GUILD_IDS)
            if commands_synced:
                discord_ready = client.is_ready()
                break
        logger.info("Logged in as %s (ID: %s); synced %s guild commands.", client.user, client.user.id if client.user else None, synced_total)
    except Exception:
        logger.exception("Failed to sync slash commands; bot remains not ready.")
        commands_synced = False
        discord_ready = False
        return


@client.event
async def on_guild_join(guild: discord.Guild):
    """Retry transient sync failures without blocking other guilds."""
    global discord_ready, commands_synced
    commands_synced = False
    discord_ready = False
    attempt = 0

    while any(current.id == guild.id for current in client.guilds) and not client.is_closed():
        try:
            count = await sync_and_record_guild(guild)
            logger.info("Synced %s commands for newly joined guild %s.", count, guild.id)
            return
        except discord.HTTPException as error:
            status = getattr(error, "status", None)
            if status not in (429, 500, 502, 503, 504):
                logger.exception("Permanent command sync failure for guild %s.", guild.id)
                return
        except (OSError, asyncio.TimeoutError, RuntimeError):
            pass
        except Exception:
            logger.exception("Unexpected command sync failure for guild %s.", guild.id)
            return

        attempt += 1
        delay = min(300.0, 5.0 * (2 ** min(attempt - 1, 6)))
        logger.warning("Temporary command sync failure for guild %s; retrying in %.1fs", guild.id, delay)
        await asyncio.sleep(delay)

    if not client.is_closed():
        SYNCED_GUILD_IDS.discard(guild.id)
        current_guild_ids = {current.id for current in client.guilds}
        commands_synced = current_guild_ids.issubset(SYNCED_GUILD_IDS)
        discord_ready = commands_synced and client.is_ready()


@client.event
async def on_guild_remove(guild: discord.Guild):
    global discord_ready, commands_synced
    SYNCED_GUILD_IDS.discard(guild.id)
    current_guild_ids = {current.id for current in client.guilds}
    commands_synced = current_guild_ids.issubset(SYNCED_GUILD_IDS)
    discord_ready = commands_synced and client.is_ready()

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