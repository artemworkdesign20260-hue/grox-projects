import asyncio
import os
import logging

import discord
from discord import app_commands, Interaction, PermissionOverwrite
from discord.ext import commands
from aiohttp import web

# Глобальні прапори стану
discord_ready = False
commands_synced = False

# Налаштування логування
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

# Інтенти
intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


# ---------- Health endpoint ----------
async def health_handler(request: web.Request) -> web.Response:
    """Повертає статус health‑check."""
    return web.json_response({
        "status": "ok",
        "discord_ready": discord_ready,
        "bot_id": str(bot.user.id) if bot.user else None,
        "guild_count": len(bot.guilds),
    })


async def start_health_server() -> web.AppRunner:
    """Запускає простий HTTP‑сервер для health‑check."""
    app = web.Application()
    app.router.add_get("/", health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logging.info(f"Health server запущено на порту {PORT}")
    return runner


# ---------- Події ----------
async def sync_guild_commands(guild: discord.Guild) -> int:
    """Синхронізує команди для одного сервера."""
    bot.tree.copy_global_to(guild=guild)
    synced = await bot.tree.sync(guild=guild)
    logging.info(
        "Slash-команди синхронізовано для сервера %s (%s): %s команд",
        guild.name, guild.id, len(synced)
    )
    return len(synced)


@bot.event
async def on_guild_join(guild: discord.Guild) -> None:
    """Синхронізує slash-команди одразу після додавання бота на сервер."""
    try:
        count = await sync_guild_commands(guild)
        logging.info(
            "Новий сервер підключено; синхронізовано %s команд для %s (%s)",
            count, guild.name, guild.id
        )
    except Exception:
        logging.exception(
            "Не вдалося синхронізувати команди після додавання на сервер %s (%s)",
            guild.name, guild.id
        )


@bot.event
async def on_ready() -> None:
    """Подія, що спрацьовує коли бот підключився до Discord."""
    global discord_ready, commands_synced
    if not commands_synced:
        try:
            # Синхронізуємо команди безпосередньо з кожним сервером,
            # щоб вони з'являлися одразу, а не чекали глобального поширення.
            synced_total = 0
            for guild in bot.guilds:
                synced_total += await sync_guild_commands(guild)
            # Зберігаємо також глобальну синхронізацію для інших серверів.
            await bot.tree.sync()
            commands_synced = True
            logging.info(
                "Синхронізацію завершено. Серверів: %s; локально синхронізовано команд: %s",
                len(bot.guilds), synced_total
            )
        except Exception:
            logging.exception("Не вдалося синхронізувати slash-команди")
            return
    discord_ready = True
    logging.info(f"Бот готовий: {bot.user} (ID: {bot.user.id})")


@bot.event
async def on_disconnect() -> None:
    """Подія, що спрацьовує при роз’єднанні з Discord."""
    global discord_ready
    discord_ready = False
    logging.warning("Бот роз’єднано від Discord")


# ---------- Команди ----------
@bot.tree.command(name="ping", description="Показує затримку бота та статус роботи.")
async def ping(interaction: Interaction) -> None:
    latency_ms = round(bot.latency * 1000, 2)
    await interaction.response.send_message(
        f"Pong! Затримка: {latency_ms} ms. Ready: {discord_ready}"
    )


@bot.tree.command(name="help", description="Список усіх доступних команд.")
async def help_cmd(interaction: Interaction) -> None:
    embed = discord.Embed(title="Доступні команди", color=discord.Color.blue())
    for cmd in bot.tree.get_commands():
        embed.add_field(name=f"/{cmd.name}", value=cmd.description or "—", inline=False)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="clear", description="Видаляє вказану кількість останніх повідомлень.")
@app_commands.describe(count="Кількість повідомлень (1‑100)")
async def clear(interaction: Interaction, count: int) -> None:
    if not interaction.user.guild_permissions.manage_messages:
        await interaction.response.send_message(
            "❌ У вас немає прав `Manage Messages`.", ephemeral=True
        )
        return
    if count < 1 or count > 100:
        await interaction.response.send_message(
            "❌ Кількість повинна бути в діапазоні 1‑100.", ephemeral=True
        )
        return
    await interaction.response.defer(ephemeral=True)
    try:
        deleted = await interaction.channel.purge(limit=count)
        await interaction.followup.send(f"✅ Видалено {len(deleted)} повідомлень.", ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send("❌ Бот не має прав видаляти повідомлення.", ephemeral=True)
    except discord.HTTPException as e:
        await interaction.followup.send(f"❌ Помилка під час видалення: {e}", ephemeral=True)


@bot.tree.command(name="kick", description="Вигнати користувача з сервера.")
@app_commands.describe(member="Користувач", reason="Причина")
async def kick(interaction: Interaction, member: discord.Member, reason: str = "Немає") -> None:
    if not interaction.user.guild_permissions.kick_members:
        await interaction.response.send_message(
            "❌ У вас немає прав `Kick Members`.", ephemeral=True
        )
        return
    await interaction.response.defer()
    try:
        await member.kick(reason=reason)
        await interaction.followup.send(
            f"✅ Користувач {member.mention} вигнано. Причина: {reason}"
        )
    except discord.Forbidden:
        await interaction.followup.send("❌ Бот не має прав кікнути цього користувача.")
    except discord.HTTPException as e:
        await interaction.followup.send(f"❌ Не вдалося кікнути: {e}")


@bot.tree.command(name="ban", description="Забанити користувача.")
@app_commands.describe(member="Користувач", reason="Причина")
async def ban(interaction: Interaction, member: discord.Member, reason: str = "Немає") -> None:
    if not interaction.user.guild_permissions.ban_members:
        await interaction.response.send_message(
            "❌ У вас немає прав `Ban Members`.", ephemeral=True
        )
        return
    await interaction.response.defer()
    try:
        await member.ban(reason=reason)
        await interaction.followup.send(
            f"✅ Користувач {member.mention} забанено. Причина: {reason}"
        )
    except discord.Forbidden:
        await interaction.followup.send("❌ Бот не має прав забанити цього користувача.")
    except discord.HTTPException as e:
        await interaction.followup.send(f"❌ Не вдалося забанити: {e}")


@bot.tree.command(name="unban", description="Зняти бан за ID користувача.")
@app_commands.describe(user_id="ID користувача")
async def unban(interaction: Interaction, user_id: int) -> None:
    if not interaction.user.guild_permissions.ban_members:
        await interaction.response.send_message(
            "❌ У вас немає прав `Ban Members`.", ephemeral=True
        )
        return
    await interaction.response.defer()
    try:
        bans = await interaction.guild.bans()
        for ban_entry in bans:
            if ban_entry.user.id == user_id:
                await interaction.guild.unban(ban_entry.user)
                await interaction.followup.send(
                    f"✅ Бан знято у користувача {ban_entry.user} (ID: {user_id})"
                )
                return
        await interaction.followup.send("❌ Користувач не знайдений у списку банів.")
    except discord.Forbidden:
        await interaction.followup.send("❌ Бот не має прав зняти бан.")
    except discord.HTTPException as e:
        await interaction.followup.send(f"❌ Не вдалося зняти бан: {e}")


@bot.tree.command(name="userinfo", description="Інформація про користувача.")
@app_commands.describe(member="Користувач")
async def userinfo(interaction: Interaction, member: discord.Member) -> None:
    embed = discord.Embed(title="Інформація про користувача", color=discord.Color.green())
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="ID", value=str(member.id), inline=False)
    embed.add_field(name="Ім'я", value=member.display_name, inline=False)
    embed.add_field(name="Акаунт створено", value=member.created_at.strftime("%Y-%m-%d %H:%M:%S"), inline=False)
    roles = ", ".join([r.mention for r in member.roles if r.name != "@everyone"])
    embed.add_field(name="Ролі", value=roles or "Немає", inline=False)
    embed.add_field(
        name="Приєднався",
        value=member.joined_at.strftime("%Y-%m-%d %H:%M:%S") if member.joined_at else "Н/Д",
        inline=False,
    )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="serverinfo", description="Інформація про сервер.")
async def serverinfo(interaction: Interaction) -> None:
    guild = interaction.guild
    embed = discord.Embed(title="Інформація про сервер", color=discord.Color.purple())
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    embed.add_field(name="Назва", value=guild.name, inline=False)
    embed.add_field(name="ID", value=str(guild.id), inline=False)
    owner_mention = guild.owner.mention if guild.owner else f"<@{guild.owner_id}>"
    embed.add_field(name="Власник", value=owner_mention, inline=False)
    embed.add_field(name="Кількість учасників", value=str(guild.member_count), inline=False)
    embed.add_field(
        name="Створено",
        value=guild.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        inline=False,
    )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="avatar", description="Показати аватар користувача.")
@app_commands.describe(member="Користувач (за замовчуванням – ви)")
async def avatar(interaction: Interaction, member: discord.Member = None) -> None:
    member = member or interaction.user
    embed = discord.Embed(title=f"Аватар {member.display_name}", color=discord.Color.orange())
    embed.set_image(url=member.display_avatar.url)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="poll", description="Створити опитування.")
@app_commands.describe(question="Питання для опитування")
async def poll(interaction: Interaction, question: str) -> None:
    await interaction.response.send_message(f"📊 **Опитування:** {question}")
    message = await interaction.original_response()
    try:
        await message.add_reaction("✅")
        await message.add_reaction("❌")
    except discord.HTTPException as e:
        logging.error(f"Не вдалося додати реакції до опитування: {e}")


# ---------- Запуск ----------
PORT = int(os.getenv("PORT", "10000"))
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")


async def main() -> None:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("DISCORD_TOKEN is required")
    await start_health_server()
    await bot.start(token, reconnect=True)


if __name__ == "__main__":
    asyncio.run(main())