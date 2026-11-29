import os
import sys
import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands

from aiohttp import web

# -------------------------------------------------
# Configuration
# -------------------------------------------------
TOKEN = os.getenv("DISCORD_TOKEN")
if not TOKEN:
    print("❌ Error: Environment variable DISCORD_TOKEN is not set.")
    sys.exit(1)

PORT = int(os.getenv("PORT", "8000"))

# Global flag that indicates whether the bot is ready (connected to Discord gateway)
discord_ready = False

# -------------------------------------------------
# Discord bot setup
# -------------------------------------------------
intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    global discord_ready
    discord_ready = True
    logging.info(f"Logged in as {bot.user} (ID: {bot.user.id})")
    # Sync commands to ensure slash commands are registered
    try:
        await bot.tree.sync()
        logging.info("Slash commands synced.")
    except Exception as e:
        logging.error(f"Failed to sync slash commands: {e}")

# /hello command
@bot.tree.command(name="hello", description="Привітальне повідомлення")
async def hello(interaction: discord.Interaction):
    await interaction.response.send_message("Привіт! Бот працює")

# /ping command
@bot.tree.command(name="ping", description="Показати затримку бота")
async def ping(interaction: discord.Interaction):
    latency_ms = round(bot.latency * 1000)
    await interaction.response.send_message(f"Pong! {latency_ms} ms")

# -------------------------------------------------
# Health HTTP server (aiohttp)
# -------------------------------------------------
async def health_handler(request):
    return web.json_response({
        "status": "ok",
        "discord_ready": discord_ready
    })

def create_app():
    app = web.Application()
    app.router.add_get("/", health_handler)
    return app

async def start_web_server():
    app = create_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logging.info(f"Health endpoint listening on http://0.0.0.0:{PORT}/")
    # Keep the web server running forever
    while True:
        await asyncio.sleep(3600)

# -------------------------------------------------
# Main entry point
# -------------------------------------------------
async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
    # Run both the web server and the Discord bot concurrently
    await asyncio.gather(
        start_web_server(),
        bot.start(TOKEN)
    )

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.info("Shutdown requested by user.")
    except Exception as exc:
        logging.exception(f"Unexpected error: {exc}")