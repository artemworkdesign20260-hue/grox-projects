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
    global discord_ready
    discord_ready = False
    await tree.sync()
    print(f"Logged in as {bot.user}")
    print("Slash commands synced.")
    discord_ready = True
    print("Discord ready flag set to True for health endpoint.")


@bot.event
async def on_disconnect():
    global discord_ready
    discord_ready = False
    print("Discord Gateway disconnected; readiness cleared.")


# ---------- Health HTTP Server ----------
async def health(request):
    """Return simple health JSON."""
    return web.json_response(
        {"status": "ok", "discord_ready": discord_ready}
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


# ---------- Main entry ----------
async def main():
    # Run both bot and web server concurrently
    bot_task = asyncio.create_task(bot.start(TOKEN))
    web_task = asyncio.create_task(start_web())

    # Wait for both (bot_task runs until bot disconnects,
    # web_task runs forever after the site is started)
    await asyncio.gather(bot_task, web_task)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nShutdown requested by user.")