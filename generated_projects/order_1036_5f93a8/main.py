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
            delay = min(max(float(retry_after or (2 ** attempt)), 0.5), 30.0)
            print(f"Temporary Discord sync error ({status}); retrying in {delay:.1f}s")
            await asyncio.sleep(delay)
        except (OSError, asyncio.TimeoutError):
            if attempt == 2:
                raise
            await asyncio.sleep(2 ** attempt)
    raise RuntimeError("Discord command synchronization failed after retries.")


@bot.event
async def on_ready():
    global discord_ready, commands_synced
    discord_ready = False
    commands_synced = False
    try:
        synced_total = 0
        for guild in bot.guilds:
            synced_total += await sync_guild_commands(guild)
    except Exception:
        import traceback; traceback.print_exc()
        return
    commands_synced = True
    discord_ready = True
    bot_id = bot.user.id if bot.user else None
    print(f"Logged in as {bot.user} (ID: {bot_id}); synced {synced_total} guild commands.")


@bot.event
async def on_guild_join(guild: discord.Guild):
    try:
        count = await sync_guild_commands(guild)
        print(f"Synced {count} commands for newly joined guild {guild.id}.")
    except Exception:
        import traceback; traceback.print_exc()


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