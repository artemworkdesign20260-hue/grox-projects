import os
import asyncio
import discord
from discord.ext import commands
from aiohttp import web

PORT = int(os.getenv("PORT", "10000"))
intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)
discord_ready = False
commands_synced = False

async def sync_guild_commands(guild):
    bot.tree.copy_global_to(guild=guild)
    synced = await bot.tree.sync(guild=guild)
    return len(synced)

@bot.event
async def on_ready():
    global discord_ready, commands_synced
    for guild in bot.guilds:
        await sync_guild_commands(guild)
    commands_synced = True
    discord_ready = True

@bot.event
async def on_resumed():
    global discord_ready
    discord_ready = commands_synced

@bot.event
async def on_guild_join(guild):
    await sync_guild_commands(guild)

@bot.event
async def on_disconnect():
    global discord_ready
    discord_ready = False

async def health_handler(request):
    return web.json_response({
        "status": "ok",
        "discord_ready": discord_ready,
        "bot_id": bot.user.id if bot.user else None,
        "guild_count": len(bot.guilds),
    })

async def start_health_server():
    app = web.Application()
    app.router.add_get("/", health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()

async def main():
    await start_health_server()
    await bot.start(os.getenv("DISCORD_TOKEN"))

def normalize_count(value):
    return max(0, min(int(value), 100))

async def clear_messages(count):
    return normalize_count(count)

@bot.tree.command(name="clear")
async def clear_command(interaction: discord.Interaction, count: int):
    await clear_messages(count)

def test_normalize_count():
    assert normalize_count(5) == 5
    assert normalize_count(-1) == 0
    assert normalize_count(101) == 100

def run_self_tests():
    test_normalize_count()

if __name__ == "__main__":
    import sys
    if "--self-test" in sys.argv:
        run_self_tests()
    else:
        asyncio.run(main())
