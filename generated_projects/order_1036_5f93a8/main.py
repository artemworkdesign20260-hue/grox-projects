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


@bot.event
async def on_ready():
    global discord_ready, commands_synced
    discord_ready = False
    bot_id = bot.user.id if bot.user else None
    print(f"Logged in as {bot.user} (ID: {bot_id})")

    # Avoid repeating the application-wide sync on every Gateway reconnect.
    if not commands_synced:
        for attempt in range(1, 4):
            try:
                await tree.sync()
                commands_synced = True
                print("Slash commands synced successfully.")
                break
            except discord.HTTPException as error:
                status = getattr(error, "status", None)
                if status not in (408, 429, 500, 502, 503, 504) or attempt == 3:
                    print(f"Slash command sync failed (HTTP {status}); bot remains not ready.")
                    return
                retry_after = getattr(error, "retry_after", None)
                try:
                    delay = min(15.0, max(1.0, float(retry_after)))
                except (TypeError, ValueError):
                    delay = float(2 ** (attempt - 1))
                print(f"Temporary command sync error; retry {attempt + 1}/3 in {delay:.1f}s.")
                await asyncio.sleep(delay)
            except Exception as error:
                print(f"Unexpected slash command sync failure: {type(error).__name__}")
                return

    if not commands_synced:
        return
    discord_ready = True
    print("Discord is ready.")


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