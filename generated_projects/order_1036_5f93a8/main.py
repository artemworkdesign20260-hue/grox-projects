import os
import asyncio
import discord
from discord import app_commands
from aiohttp import web

# ---------- Configuration ----------
TOKEN = os.getenv("DISCORD_TOKEN")
if not TOKEN:
    raise RuntimeError("Змінна оточення DISCORD_TOKEN не встановлена")

PORT = int(os.getenv("PORT", "8000"))

# Global flag for health endpoint
discord_ready = False
commands_synced = False
SYNCED_GUILD_IDS: set[int] = set()
GUILD_SYNC_LOCKS: dict[int, asyncio.Lock] = {}


def guild_sync_lock(guild_id: int) -> asyncio.Lock:
    return GUILD_SYNC_LOCKS.setdefault(guild_id, asyncio.Lock())

# ---------- Discord Bot ----------
intents = discord.Intents.default()
bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)


@tree.command(name="hello", description="Привітальне повідомлення")
async def hello(interaction: discord.Interaction):
    await interaction.response.send_message("Привіт! Бот працює")


@tree.command(name="ping", description="Показати затримку бота")
async def ping(interaction: discord.Interaction):
    latency_ms = round(bot.latency * 1000)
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
            try:
                delay = float(retry_after)
                if not delay > 0:
                    raise ValueError("Invalid Discord retry_after")
                delay = min(delay, 900.0)
            except (TypeError, ValueError):
                delay = min(300.0, float(2 ** (attempt + 1)))
            print(f"Temporary Discord sync error ({status}); retrying in {delay:.1f}s")
            await asyncio.sleep(delay)
        except (OSError, asyncio.TimeoutError):
            if attempt == 2:
                raise
            await asyncio.sleep(min(300.0, float(2 ** (attempt + 1))))
    raise RuntimeError("Discord command synchronization failed after retries.")


async def sync_and_record_guild(guild: discord.Guild) -> int:
    """Serialize command sync for one guild and update aggregate readiness."""
    global discord_ready, commands_synced
    async with guild_sync_lock(guild.id):
        count = await sync_guild_commands(guild)
        SYNCED_GUILD_IDS.add(guild.id)
        current_guild_ids = {current.id for current in bot.guilds}
        commands_synced = current_guild_ids.issubset(SYNCED_GUILD_IDS)
        discord_ready = commands_synced and bot.is_ready()
        return count


@bot.event
async def on_ready():
    global discord_ready, commands_synced
    discord_ready = False
    commands_synced = False
    SYNCED_GUILD_IDS.clear()
    attempt = 0
    synced_this_pass = set()

    while not bot.is_closed():
        try:
            while True:
                synced_total = 0
                for guild in list(bot.guilds):
                    if guild.id in synced_this_pass:
                        continue
                    synced_total += await sync_and_record_guild(guild)
                    synced_this_pass.add(guild.id)

                current_guild_ids = {guild.id for guild in bot.guilds}
                if current_guild_ids.issubset(synced_this_pass):
                    commands_synced = True
                    discord_ready = bot.is_ready()
                    bot_id = bot.user.id if bot.user else None
                    print(
                        f"Logged in as {bot.user} (ID: {bot_id}); "
                        f"synced {synced_total} guild commands."
                    )
                    return

        except discord.HTTPException as error:
            status = getattr(error, "status", None)
            if status not in (429, 500, 502, 503, 504):
                import traceback; traceback.print_exc()
                commands_synced = False
                discord_ready = False
                return
            retry_after = getattr(error, "retry_after", None)
            try:
                delay = float(retry_after)
                if not delay > 0:
                    raise ValueError("Invalid Discord retry_after")
                delay = min(delay, 900.0)
            except (TypeError, ValueError):
                delay = min(300.0, 5.0 * (2 ** min(attempt, 6)))
        except (OSError, asyncio.TimeoutError):
            delay = min(300.0, 5.0 * (2 ** min(attempt, 6)))
        except Exception:
            import traceback; traceback.print_exc()
            commands_synced = False
            discord_ready = False
            return

        attempt += 1
        print(
            f"Temporary initial Discord command sync failure; "
            f"retrying in {delay:.1f}s (attempt {attempt})."
        )
        await asyncio.sleep(delay)

    commands_synced = False
    discord_ready = False


@bot.event
async def on_guild_join(guild: discord.Guild):
    """Retry transient sync failures without blocking other guilds."""
    global discord_ready, commands_synced
    commands_synced = False
    discord_ready = False
    attempt = 0

    while any(current.id == guild.id for current in bot.guilds) and not bot.is_closed():
        try:
            count = await sync_and_record_guild(guild)
            print(f"Synced {count} commands for newly joined guild {guild.id}.")
            return
        except discord.HTTPException as error:
            status = getattr(error, "status", None)
            if status not in (429, 500, 502, 503, 504):
                import traceback; traceback.print_exc()
                return
        except (OSError, asyncio.TimeoutError, RuntimeError):
            pass
        except Exception:
            import traceback; traceback.print_exc()
            return

        attempt += 1
        delay = min(300.0, 5.0 * (2 ** min(attempt - 1, 6)))
        print(f"Temporary command sync failure for guild {guild.id}; retrying in {delay:.1f}s")
        await asyncio.sleep(delay)

    if not bot.is_closed():
        SYNCED_GUILD_IDS.discard(guild.id)
        current_guild_ids = {current.id for current in bot.guilds}
        commands_synced = current_guild_ids.issubset(SYNCED_GUILD_IDS)
        discord_ready = commands_synced and bot.is_ready()


@bot.event
async def on_guild_remove(guild: discord.Guild):
    global discord_ready, commands_synced
    SYNCED_GUILD_IDS.discard(guild.id)
    current_guild_ids = {current.id for current in bot.guilds}
    commands_synced = current_guild_ids.issubset(SYNCED_GUILD_IDS)
    discord_ready = commands_synced and bot.is_ready()

@bot.event
async def on_disconnect():
    global discord_ready
    discord_ready = False
    print("Discord Gateway disconnected; readiness reset.")


@bot.event
async def on_resumed():
    global discord_ready
    discord_ready = commands_synced
    print("Discord Gateway session resumed; commands_synced=%s" % commands_synced)


# ---------- Health HTTP Server ----------
async def health(request):
    """Return simple health JSON."""
    return web.json_response(
        {
            "status": "ok",
            "discord_ready": discord_ready,
            "bot_id": bot.user.id if bot.user else None,
            "guild_count": len(bot.guilds),
        }
    )


async def start_web():
    """Start the aiohttp web server."""
    app = web.Application()
    app.router.add_get("/", health)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    print(f"Health endpoint listening on http://0.0.0.0:{PORT}/")
    return runner


# ---------- Main entry ----------
async def main():
    # Start health first, then run the Gateway; always clean up HTTP on exit.
    runner = await start_web()
    try:
        await bot.start(TOKEN)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nShutdown requested by user.")