import os
import asyncio

import discord
from discord import app_commands, Interaction, Intents
from discord.ext import commands

from aiohttp import web

# ----------------------------------------------------------------------
# Configuration & globals
# ----------------------------------------------------------------------
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
if not DISCORD_TOKEN:
    raise RuntimeError("Environment variable DISCORD_TOKEN is not set")

PORT = int(os.getenv("PORT", "8000"))          # health‑check HTTP port
DISCORD_READY = False                          # will be toggled in on_ready

# ----------------------------------------------------------------------
# Discord bot definition
# ----------------------------------------------------------------------
intents = Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)


@bot.event
async def on_ready() -> None:
    """Called when the bot has successfully connected to Discord."""
    global DISCORD_READY
    DISCORD_READY = True
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")
    try:
        synced = await bot.tree.sync()
        print(f"Synced {len(synced)} slash commands.")
    except Exception as exc:  # pragma: no cover
        print(f"Failed to sync commands: {exc}")


# ----------------------------------------------------------------------
# Slash commands
# ----------------------------------------------------------------------
@app_commands.command(name="hello", description="Привітальне повідомлення")
async def hello(interaction: Interaction) -> None:
    await interaction.response.send_message("Привіт! Бот працює")


@app_commands.command(name="ping", description="Показати затримку бота")
async def ping(interaction: Interaction) -> None:
    latency_ms = round(bot.latency * 1000)
    await interaction.response.send_message(f"Pong! Latency: {latency_ms} ms")


# Register commands in the bot's command tree
bot.tree.add_command(hello)
bot.tree.add_command(ping)


# ----------------------------------------------------------------------
# Health‑check HTTP server
# ----------------------------------------------------------------------
async def health(request: web.Request) -> web.Response:
    """Return JSON with bot status."""
    return web.json_response(
        {"status": "ok", "discord_ready": DISCORD_READY}
    )


def create_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/", health)
    return app


# ----------------------------------------------------------------------
# Main entry point – run HTTP server and Discord bot concurrently
# ----------------------------------------------------------------------
async def main() -> None:
    # Start HTTP health‑check server
    app = create_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=PORT)
    await site.start()
    print(f"Health server listening on http://0.0.0.0:{PORT}")

    # Run the Discord bot (this call blocks until the bot is stopped)
    try:
        await bot.start(DISCORD_TOKEN)
    finally:
        # Clean shutdown of the HTTP server if the bot stops
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Shutdown requested by user.")