import asyncio
import os
import logging
from collections import OrderedDict

import aiohttp
import discord
from discord import app_commands, Interaction
from discord.ext import commands
from aiohttp import web

# Глобальні прапори стану
discord_ready = False
commands_synced = False
SYNCED_GUILD_IDS: set[int] = set()
STATE_LOCK = asyncio.Lock()
# Prevent overlapping on_ready handlers from duplicating guild-wide sync passes.
READY_SYNC_LOCK = asyncio.Lock()
# Fixed striped locks avoid an ever-growing per-guild lock dictionary.
GUILD_SYNC_LOCKS = [asyncio.Lock() for _ in range(32)]


def guild_sync_lock(guild_id: int) -> asyncio.Lock:
    """Return a bounded lock stripe for this guild."""
    return GUILD_SYNC_LOCKS[hash(guild_id) % len(GUILD_SYNC_LOCKS)]

# Налаштування логування
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

# Інтенти
intents = discord.Intents.default()
# Потрібно ввімкнути Message Content Intent у Discord Developer Portal.
intents.message_content = True
# Дозволяє боту отримувати приватні повідомлення (DM).
intents.dm_messages = True
bot = commands.Bot(
    command_prefix="!",
    intents=intents,
    help_command=None,
    allowed_mentions=discord.AllowedMentions.none(),
)

# Явно дозволяємо глобальні slash-команди в серверах і DM з ботом.
# Особисті приватні канали (user-installed apps) залишаємо вимкненими.
bot.tree.allowed_contexts = app_commands.AppCommandContext(
    guild=True,
    dm_channel=True,
    private_channel=False,
)
bot.tree.allowed_installs = app_commands.AppInstallationType(
    guild=True,
    user=False,
)

CHAT_HISTORY: OrderedDict[str, list[dict[str, str]]] = OrderedDict()
# Includes queued and running requests; protects active sessions from LRU eviction.
ACTIVE_CHAT_COUNTS: dict[str, int] = {}
# Bound queued + running AI message handlers to avoid unbounded task/history growth.
ACTIVE_CHAT_REQUESTS = 0
MAX_ACTIVE_CHAT_REQUESTS = 32
GROQ_SEMAPHORE = asyncio.Semaphore(4)
MAX_CHAT_SESSIONS = 500
MAX_HISTORY_MESSAGES = 8
MAX_HISTORY_CHARS = 8000
MAX_MESSAGE_CHARS = 2500
# Fixed striped locks serialize updates to the same conversation without an unbounded lock map.
CHAT_LOCKS = [asyncio.Lock() for _ in range(32)]
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")


def trim_chat_history(history: list[dict[str, str]]) -> None:
    """Keep recent context within a safe character/token budget."""
    if len(history) > MAX_HISTORY_MESSAGES:
        del history[:-MAX_HISTORY_MESSAGES]
    while history and sum(len(item.get("content", "")) for item in history) > MAX_HISTORY_CHARS:
        history.pop(0)


async def generate_chat_reply(message: discord.Message, prompt: str) -> str:
    """Генерує відповідь через Groq; історія обмежена останніми повідомленнями."""
    api_key = os.getenv("GROQ_API_KEY")

    history_key = f"{message.guild.id if message.guild else 'dm'}:{message.channel.id}:{message.author.id}"
    history = CHAT_HISTORY.setdefault(history_key, [])
    CHAT_HISTORY.move_to_end(history_key)
    while len(CHAT_HISTORY) > MAX_CHAT_SESSIONS:
        inactive_key = next(
            (key for key in CHAT_HISTORY if ACTIVE_CHAT_COUNTS.get(key, 0) == 0),
            None,
        )
        if inactive_key is None:
            # Temporary overflow is safer than deleting context currently in use.
            break
        CHAT_HISTORY.pop(inactive_key, None)
    command_catalog = "\n".join(
        f"/{command.name} — {command.description or 'Опис відсутній'}"
        for command in bot.tree.get_commands()
    )
    normalized_prompt = prompt.casefold()
    asks_for_command_list = (
        "команд" in normalized_prompt
        and any(
            word in normalized_prompt
            for word in ("список", "перелік", "покажи", "усі", "всі", "які")
        )
    ) or any(
        phrase in normalized_prompt
        for phrase in (
            "list all commands", "show commands", "available commands",
            "що ти вмієш", "що ти можеш", "чим можеш допомогти",
            "які в тебе можливості", "what can you do", "what are your capabilities"
        )
    )
    if asks_for_command_list:
        answer = (
            "Я можу спілкуватися в особистих повідомленнях, відповідати на згадки "
            "та відповіді на мої повідомлення на сервері. Також я маю такі slash-команди "
            "(використовуй /):\n\n" + command_catalog
            + "\n\nДля /clear, /kick, /ban та /unban потрібні відповідні права на сервері."
        )
        history.extend([
            {"role": "user", "content": prompt[:MAX_MESSAGE_CHARS]},
            {"role": "assistant", "content": answer},
        ])
        trim_chat_history(history)
        return answer[:1900]
    if not api_key:
        return "Я можу відповідати на команди, але розмовний ШІ ще не налаштований: потрібно додати GROQ_API_KEY у налаштування Render."
    system_prompt = (
        "Ти дружній Discord-бот Grox Builder. Відповідай мовою користувача, коротко й зрозуміло. "
        "КРИТИЧНО: не вигадуй команд, функцій, інтеграцій або доступу до актуальних даних. "
        "Ти можеш спілкуватися в особистих повідомленнях і відповідати на згадки на сервері. "
        "Ти можеш виконувати лише команди, наведені в каталозі нижче. Усі вони є slash-командами Discord "
        "і викликаються через /, не через !. Не стверджуй, що існують !weather, !time, !translate, "
        "!remind, !roll, !quote, !stats, !info або будь-які інші команди, яких немає в каталозі. "
        "Не заявляй, що вмієш показувати погоду, час, курси валют, перекладати, створювати нагадування, "
        "кидати кубики чи генерувати цитати: таких можливостей у поточній версії немає. "
        "Якщо користувач питає про недоступну функцію, чесно скажи, що її поки немає. "
        "Не вигадуй результат виконання команд; для запуску команди попроси використати її в Discord.\n\n"
        "Фактичний каталог slash-команд:\n" + command_catalog
    )
    messages = [
        {"role": "system", "content": system_prompt},
        *history[-MAX_HISTORY_MESSAGES:],
        {"role": "user", "content": prompt[:MAX_MESSAGE_CHARS]},
    ]
    timeout = aiohttp.ClientTimeout(total=25, connect=8)
    request_payload = {"model": GROQ_MODEL, "messages": messages, "temperature": 0.7, "max_tokens": 700}
    data = None
    async with GROQ_SEMAPHORE:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for attempt in range(1, 4):
                try:
                    async with session.post(
                        GROQ_CHAT_URL,
                        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                        json=request_payload,
                    ) as response:
                        if response.status == 200:
                            data = await response.json()
                            break
                        detail = (await response.text())[:300]
                        if response.status not in (408, 429, 500, 502, 503, 504) or attempt == 3:
                            logging.error("Groq chat API returned HTTP %s (attempt %s): %s", response.status, attempt, detail)
                            raise RuntimeError(f"Groq API HTTP {response.status}")
                        retry_after = response.headers.get("Retry-After", "")
                        try:
                            delay = min(8.0, max(1.0, float(retry_after)))
                        except (TypeError, ValueError):
                            delay = min(8.0, 2 ** (attempt - 1))
                        logging.warning("Groq transient HTTP %s; retry %s/3 in %.1fs", response.status, attempt + 1, delay)
                        await asyncio.sleep(delay)
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    if attempt == 3:
                        raise
                    delay = min(8.0, 2 ** (attempt - 1))
                    logging.warning("Groq network timeout/error; retry %s/3 in %.1fs", attempt + 1, delay)
                    await asyncio.sleep(delay)

    try:
        answer = data["choices"][0]["message"]["content"].strip()
    except (TypeError, KeyError, IndexError, AttributeError) as error:
        logging.error("Groq returned an unexpected response structure")
        raise RuntimeError("Groq returned an invalid response") from error
    if not answer:
        raise RuntimeError("Groq returned an empty answer")
    history.extend([{"role": "user", "content": prompt[:MAX_MESSAGE_CHARS]}, {"role": "assistant", "content": answer}])
    trim_chat_history(history)
    return answer[:1900]



# ---------- Health endpoint ----------
async def health_handler(request: web.Request) -> web.Response:
    """Liveness endpoint: process is responding, even during Discord reconnects."""
    return web.json_response({
        "status": "ok",
        "discord_ready": discord_ready,
        "bot_id": bot.user.id if bot.user else None,
        "guild_count": len(bot.guilds),
    })


async def readiness_handler(request: web.Request) -> web.Response:
    """Readiness endpoint: return 503 until Discord and command sync are ready."""
    ready = discord_ready and bot.is_ready() and commands_synced
    payload = {
        "status": "ready" if ready else "not_ready",
        "discord_ready": discord_ready,
        "commands_synced": commands_synced,
        "bot_id": bot.user.id if bot.user else None,
        "guild_count": len(bot.guilds),
    }
    return web.json_response(payload, status=200 if ready else 503)


async def start_health_server() -> web.AppRunner:
    """Start liveness and readiness endpoints."""
    app = web.Application()
    app.router.add_get("/", health_handler)
    app.router.add_get("/readyz", readiness_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logging.info(f"Health server запущено на порту {PORT}")
    return runner


# ---------- Події ----------
async def sync_guild_commands(guild: discord.Guild) -> int:
    """Синхронізує команди для одного сервера з обмеженими повторами."""
    for attempt in range(1, 4):
        try:
            bot.tree.copy_global_to(guild=guild)
            synced = await bot.tree.sync(guild=guild)
            logging.info(
                "Slash-команди синхронізовано для сервера %s (%s): %s команд",
                guild.name, guild.id, len(synced)
            )
            return len(synced)
        except discord.HTTPException as error:
            if getattr(error, "status", None) not in (408, 429, 500, 502, 503, 504) or attempt == 3:
                raise
            retry_after = getattr(error, "retry_after", None)
            try:
                delay = float(retry_after)
                if not delay > 0:
                    raise ValueError("Invalid Discord retry_after")
                delay = min(delay, 900.0)
            except (TypeError, ValueError):
                delay = min(300.0, float(2 ** (attempt - 1)))
            logging.warning(
                "Тимчасова помилка синхронізації guild %s; повтор %s/3 через %.1fs",
                guild.id, attempt + 1, delay,
            )
            await asyncio.sleep(delay)
        except (OSError, asyncio.TimeoutError):
            if attempt == 3:
                raise
            delay = min(300.0, float(2 ** (attempt - 1)))
            logging.warning(
                "Мережева помилка синхронізації guild %s; повтор %s/3 через %.1fs",
                guild.id, attempt + 1, delay,
            )
            await asyncio.sleep(delay)
    raise RuntimeError("Не вдалося синхронізувати команди сервера після 3 спроб")


async def sync_and_record_guild(guild: discord.Guild) -> int:
    """Serialize syncs for one guild and update aggregate readiness safely."""
    global discord_ready, commands_synced
    async with guild_sync_lock(guild.id):
        count = await sync_guild_commands(guild)
        async with STATE_LOCK:
            SYNCED_GUILD_IDS.add(guild.id)
            current_guild_ids = {current_guild.id for current_guild in bot.guilds}
            commands_synced = current_guild_ids.issubset(SYNCED_GUILD_IDS)
            discord_ready = commands_synced and bot.is_ready()
        return count


@bot.event
async def on_guild_join(guild: discord.Guild) -> None:
    """Synchronize a newly joined guild with retries without blocking other guilds."""
    global discord_ready, commands_synced
    attempt = 0

    async with STATE_LOCK:
        commands_synced = False
        discord_ready = False

    while any(current_guild.id == guild.id for current_guild in bot.guilds) and not bot.is_closed():
        try:
            count = await sync_and_record_guild(guild)
            logging.info(
                "Новий сервер підключено; синхронізовано %s команд для %s (%s); "
                "all_guilds_synced=%s",
                count, guild.name, guild.id, commands_synced
            )
            return
        except discord.HTTPException as error:
            status = getattr(error, "status", None)
            if status not in (408, 429, 500, 502, 503, 504):
                logging.exception(
                    "Постійна помилка синхронізації команд для сервера %s (%s)",
                    guild.name, guild.id
                )
                return

            attempt += 1
            retry_after = getattr(error, "retry_after", None)
            try:
                delay = min(900.0, max(1.0, float(retry_after)))
            except (TypeError, ValueError):
                delay = min(300.0, 5.0 * (2 ** min(attempt - 1, 6)))
            logging.warning(
                "Тимчасова помилка синхронізації guild %s (HTTP %s); "
                "повтор %s через %.1fs",
                guild.id, status, attempt + 1, delay,
            )
            await asyncio.sleep(delay)
        except (OSError, asyncio.TimeoutError) as error:
            attempt += 1
            delay = min(300.0, 5.0 * (2 ** min(attempt - 1, 6)))
            logging.warning(
                "Мережева помилка синхронізації guild %s (%s); повтор через %.1fs",
                guild.id, type(error).__name__, delay,
            )
            await asyncio.sleep(delay)
        except Exception:
            logging.exception(
                "Неочікувана помилка синхронізації команд для сервера %s (%s)",
                guild.name, guild.id
            )
            return

    if not bot.is_closed():
        async with STATE_LOCK:
            SYNCED_GUILD_IDS.discard(guild.id)
            current_guild_ids = {current_guild.id for current_guild in bot.guilds}
            commands_synced = current_guild_ids.issubset(SYNCED_GUILD_IDS)
            discord_ready = commands_synced and bot.is_ready()


@bot.event
async def on_guild_remove(guild: discord.Guild) -> None:
    """Remove departed guilds from synchronization state."""
    global discord_ready, commands_synced
    async with STATE_LOCK:
        SYNCED_GUILD_IDS.discard(guild.id)
        current_guild_ids = {current_guild.id for current_guild in bot.guilds}
        commands_synced = current_guild_ids.issubset(SYNCED_GUILD_IDS)
        discord_ready = commands_synced and bot.is_ready()


@bot.event
async def on_ready() -> None:
    """Synchronize every current guild and retry temporary failures until ready."""
    global discord_ready, commands_synced
    async with READY_SYNC_LOCK:
        userinfo_command = bot.tree.get_command("userinfo")
        if userinfo_command is not None:
            for parameter in userinfo_command.parameters:
                logging.info("Перевірка параметра /userinfo.%s: required=%s", parameter.name, parameter.required)

        async with STATE_LOCK:
            if commands_synced:
                discord_ready = bot.is_ready()
                return
            discord_ready = False

        attempt = 0
        synced_this_pass: set[int] = set()
        while not bot.is_closed():
            try:
                while True:
                    guilds = list(bot.guilds)
                    for guild in guilds:
                        if guild.id in synced_this_pass:
                            continue
                        await sync_and_record_guild(guild)
                        synced_this_pass.add(guild.id)

                    async with STATE_LOCK:
                        current_guild_ids = {guild.id for guild in bot.guilds}
                        if current_guild_ids.issubset(synced_this_pass):
                            commands_synced = True
                            discord_ready = bot.is_ready()
                            break

                logging.info(
                    "Локальну синхронізацію завершено. Серверів: %s",
                    len(bot.guilds)
                )
                logging.info(f"Бот готовий: {bot.user} (ID: {bot.user.id})")
                return

            except discord.HTTPException as error:
                status = getattr(error, "status", None)
                if status not in (408, 429, 500, 502, 503, 504):
                    async with STATE_LOCK:
                        commands_synced = False
                        discord_ready = False
                    logging.exception("Постійна помилка синхронізації slash-команд.")
                    return
                retry_after = getattr(error, "retry_after", None)
                try:
                    delay = float(retry_after)
                    if not delay > 0:
                        raise ValueError("Invalid Discord retry_after")
                    delay = min(delay, 900.0)
                except (TypeError, ValueError):
                    delay = min(300.0, 5.0 * (2 ** min(attempt, 6)))
            except (OSError, asyncio.TimeoutError) as error:
                delay = min(300.0, 5.0 * (2 ** min(attempt, 6)))
                logging.warning(
                    "Мережева помилка початкової синхронізації (%s).",
                    type(error).__name__,
                )
            except Exception:
                async with STATE_LOCK:
                    commands_synced = False
                    discord_ready = False
                logging.exception("Не вдалося синхронізувати slash-команди; бот не готовий.")
                return

            attempt += 1
            logging.warning(
                "Тимчасова помилка початкової синхронізації; повтор %s через %.1fs.",
                attempt, delay,
            )
            await asyncio.sleep(delay)

        async with STATE_LOCK:
            commands_synced = False
            discord_ready = False


@bot.event
async def on_disconnect() -> None:
    """Подія, що спрацьовує при роз’єднанні з Discord."""
    global discord_ready
    discord_ready = False
    logging.warning("Бот роз’єднано від Discord")


@bot.event
async def on_resumed() -> None:
    """Відновлює готовність лише якщо команди вже успішно синхронізовані."""
    global discord_ready, commands_synced
    discord_ready = commands_synced
    logging.info(
        "З'єднання з Discord відновлено; commands_synced=%s",
        commands_synced,
    )



@bot.event
async def on_message(message: discord.Message) -> None:
    """Відповідає на згадки, відповіді на повідомлення бота та приватні повідомлення."""
    if message.author.bot:
        return
    logging.info(
        "Отримано повідомлення: author_id=%s guild_id=%s channel_id=%s",
        message.author.id, message.guild.id if message.guild else "DM", message.channel.id
    )
    await bot.process_commands(message)
    is_dm = message.guild is None
    is_mentioned = bot.user is not None and bot.user in message.mentions
    is_reply_to_bot = False
    if message.reference and message.reference.message_id:
        try:
            referenced = message.reference.resolved
            if referenced is None:
                referenced = await message.channel.fetch_message(message.reference.message_id)
            is_reply_to_bot = (
                bot.user is not None
                and isinstance(referenced, discord.Message)
                and referenced.author.id == bot.user.id
            )
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            logging.debug("Не вдалося прочитати повідомлення, на яке відповіли.")
    logging.info(
        "Перевірка відповіді: is_dm=%s is_mentioned=%s is_reply_to_bot=%s",
        is_dm, is_mentioned, is_reply_to_bot
    )
    if not (is_dm or is_mentioned or is_reply_to_bot):
        return
    logging.info("Повідомлення прийнято для AI-відповіді")
    prompt = message.content
    if bot.user:
        prompt = prompt.replace(f"<@{bot.user.id}>", "").replace(f"<@!{bot.user.id}>", "").strip()
    if not prompt:
        prompt = "Привіт! Коротко розкажи, чим можеш допомогти."
    global ACTIVE_CHAT_REQUESTS
    if ACTIVE_CHAT_REQUESTS >= MAX_ACTIVE_CHAT_REQUESTS:
        try:
            await message.reply(
                "Зараз забагато запитів. Спробуй ще раз трохи пізніше.",
                mention_author=False,
            )
        except discord.HTTPException:
            logging.warning("Не вдалося повідомити про перевантаження AI-черги.")
        return

    ACTIVE_CHAT_REQUESTS += 1
    history_key = f"{message.guild.id if message.guild else 'dm'}:{message.channel.id}:{message.author.id}"
    conversation_lock = CHAT_LOCKS[hash(history_key) % len(CHAT_LOCKS)]
    ACTIVE_CHAT_COUNTS[history_key] = ACTIVE_CHAT_COUNTS.get(history_key, 0) + 1
    try:
        async with conversation_lock:
            async with message.channel.typing():
                answer = await generate_chat_reply(message, prompt)
        await message.reply(answer, mention_author=False)
    except Exception:
        logging.exception("Помилка під час генерації відповіді в чаті")
        try:
            await message.reply("Вибач, зараз не можу сформувати відповідь. Спробуй ще раз трохи пізніше.", mention_author=False)
        except discord.HTTPException:
            logging.exception("Не вдалося надіслати повідомлення про помилку в чаті")
    finally:
        ACTIVE_CHAT_REQUESTS = max(0, ACTIVE_CHAT_REQUESTS - 1)
        remaining = ACTIVE_CHAT_COUNTS.get(history_key, 1) - 1
        if remaining > 0:
            ACTIVE_CHAT_COUNTS[history_key] = remaining
        else:
            ACTIVE_CHAT_COUNTS.pop(history_key, None)

        logging.exception("Помилка під час генерації відповіді в чаті")
        try:
            await message.reply("Вибач, зараз не можу сформувати відповідь. Спробуй ще раз трохи пізніше.", mention_author=False)
        except discord.HTTPException:
            logging.exception("Не вдалося надіслати повідомлення про помилку в чаті")


# ---------- Діагностика Discord interactions ----------
@bot.listen("on_interaction")
async def log_interaction(interaction: discord.Interaction) -> None:
    """Логує взаємодію, не замінюючи штатний обробник slash-команд."""
    data = interaction.data if isinstance(interaction.data, dict) else {}
    command_name = data.get("name", "unknown")
    logging.info(
        "Отримано Discord interaction: type=%s id=%s command=%s guild_id=%s user_id=%s",
        interaction.type,
        interaction.id,
        command_name,
        interaction.guild_id,
        interaction.user.id,
    )


@bot.tree.error
async def on_app_command_error(
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
) -> None:
    """Не залишає slash-команди без відповіді при помилці виконання."""
    command_name = (
        interaction.command.qualified_name
        if interaction.command is not None
        else "unknown"
    )
    logging.error(
        "Помилка slash-команди: command=%s error_type=%s",
        command_name,
        type(error).__name__,
        exc_info=(type(error), error, error.__traceback__),
    )
    message = "Під час виконання команди сталася помилка. Подробиці записано в журнал."
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except discord.HTTPException:
        logging.exception("Не вдалося надіслати повідомлення про помилку slash-команди")


# ---------- Команди ----------
@bot.tree.command(name="ping", description="Показує затримку бота та статус роботи.")
async def ping(interaction: Interaction) -> None:
    logging.info("Початок /ping: interaction_id=%s guild_id=%s", interaction.id, interaction.guild_id)
    latency_ms = round(bot.latency * 1000, 2)
    await interaction.response.send_message(
        f"Pong! Затримка: {latency_ms} ms. Ready: {discord_ready}"
    )
    logging.info("Команду /ping успішно виконано: interaction_id=%s", interaction.id)


@bot.tree.command(name="help", description="Список усіх доступних команд.")
async def help_cmd(interaction: Interaction) -> None:
    logging.info("Початок /help: interaction_id=%s guild_id=%s", interaction.id, interaction.guild_id)
    embed = discord.Embed(title="Доступні команди", color=discord.Color.blue())
    for cmd in bot.tree.get_commands():
        embed.add_field(name=f"/{cmd.name}", value=cmd.description or "—", inline=False)
    await interaction.response.send_message(embed=embed)
    logging.info("Команду /help успішно виконано: interaction_id=%s", interaction.id)


@bot.tree.command(name="clear", description="Видаляє вказану кількість останніх повідомлень.")
@app_commands.guild_only()
@app_commands.describe(count="Кількість повідомлень (1‑100)")
async def clear(interaction: Interaction, count: int) -> None:
    await interaction.response.defer(ephemeral=True)
    if not isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
        await interaction.followup.send(
            "❌ Ця команда працює лише в текстових каналах або гілках.", ephemeral=True
        )
        return
    if not interaction.user.guild_permissions.manage_messages:
        await interaction.followup.send(
            "❌ У вас немає прав `Manage Messages`.", ephemeral=True
        )
        return
    if count < 1 or count > 100:
        await interaction.followup.send(
            "❌ Кількість повинна бути в діапазоні 1‑100.", ephemeral=True
        )
        return
    bot_member = interaction.guild.me
    channel_permissions = (
        interaction.channel.permissions_for(bot_member)
        if bot_member is not None
        else None
    )
    if (
        channel_permissions is None
        or not channel_permissions.manage_messages
        or not channel_permissions.read_message_history
    ):
        await interaction.followup.send(
            "❌ Боту потрібні права `Manage Messages` і `Read Message History` у цьому каналі.",
            ephemeral=True,
        )
        return
    try:
        try:
            deleted = await interaction.channel.purge(limit=count, bulk=True)
        except discord.HTTPException as error:
            if getattr(error, "code", None) != 50034:
                raise
            deleted = await interaction.channel.purge(limit=count, bulk=False)
        await interaction.followup.send(f"✅ Видалено {len(deleted)} повідомлень.", ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send("❌ Бот не має прав видаляти повідомлення.", ephemeral=True)
    except discord.HTTPException:
        logging.exception("Discord API error while clearing messages")
        await interaction.followup.send(
            "❌ Discord не зміг видалити повідомлення. Перевір права та повтори спробу.",
            ephemeral=True,
        )


@bot.tree.command(name="kick", description="Вигнати користувача з сервера.")
@app_commands.guild_only()
@app_commands.describe(member="Користувач", reason="Причина")
async def kick(interaction: Interaction, member: discord.Member, reason: str = "Немає") -> None:
    await interaction.response.defer()
    if len(reason) > 450:
        await interaction.followup.send("❌ Причина має бути не довшою за 450 символів.", ephemeral=True)
        return
    guild = interaction.guild
    if not interaction.user.guild_permissions.kick_members:
        await interaction.followup.send(
            "❌ У вас немає прав `Kick Members`.", ephemeral=True
        )
        return
    bot_member = guild.me
    if bot_member is None or not bot_member.guild_permissions.kick_members:
        await interaction.followup.send(
            "❌ Бот не має серверного права `Kick Members`.", ephemeral=True
        )
        return
    if member.id in (guild.owner_id, bot.user.id, interaction.user.id):
        await interaction.followup.send(
            "❌ Не можна вигнати власника сервера, самого бота або себе.", ephemeral=True
        )
        return
    if member.top_role >= bot_member.top_role:
        await interaction.followup.send(
            "❌ Роль бота має бути вища за роль цього користувача.", ephemeral=True
        )
        return
    if interaction.user.id != guild.owner_id and member.top_role >= interaction.user.top_role:
        await interaction.followup.send(
            "❌ Ваша найвища роль має бути вища за роль цього користувача.", ephemeral=True
        )
        return
    try:
        await member.kick(reason=reason)
        await interaction.followup.send(
            f"✅ Користувач {member.mention} вигнано. Причина: {reason}"
        )
    except discord.Forbidden:
        await interaction.followup.send("❌ Бот не має прав кікнути цього користувача.")
    except discord.HTTPException:
        logging.exception("Discord API error while kicking member")
        await interaction.followup.send("❌ Discord не зміг виконати кік. Спробуй ще раз.")


@bot.tree.command(name="ban", description="Забанити користувача.")
@app_commands.guild_only()
@app_commands.describe(target="Користувач для бану", reason="Причина")
async def ban(interaction: Interaction, target: discord.Member, reason: str = "Немає") -> None:
    await interaction.response.defer()
    if len(reason) > 450:
        await interaction.followup.send("❌ Причина має бути не довшою за 450 символів.", ephemeral=True)
        return
    guild = interaction.guild
    if not interaction.user.guild_permissions.ban_members:
        await interaction.followup.send(
            "❌ У вас немає прав `Ban Members`.", ephemeral=True
        )
        return
    bot_member = guild.me
    if bot_member is None or not bot_member.guild_permissions.ban_members:
        await interaction.followup.send(
            "❌ Бот не має серверного права `Ban Members`.", ephemeral=True
        )
        return
    if target.id in (guild.owner_id, bot.user.id, interaction.user.id):
        await interaction.followup.send(
            "❌ Не можна забанити власника сервера, самого бота або себе.", ephemeral=True
        )
        return
    if target.top_role >= bot_member.top_role:
        await interaction.followup.send(
            "❌ Роль бота має бути вища за роль цього користувача.", ephemeral=True
        )
        return
    if interaction.user.id != guild.owner_id and target.top_role >= interaction.user.top_role:
        await interaction.followup.send(
            "❌ Ваша найвища роль має бути вища за роль цього користувача.", ephemeral=True
        )
        return
    try:
        await target.ban(reason=reason)
        await interaction.followup.send(
            f"✅ Користувач {target.mention} забанено. Причина: {reason}"
        )
    except discord.Forbidden:
        await interaction.followup.send("❌ Бот не має прав забанити цього користувача.")
    except discord.HTTPException:
        logging.exception("Discord API error while banning member")
        await interaction.followup.send("❌ Discord не зміг виконати бан. Спробуй ще раз.")


@bot.tree.command(name="unban", description="Зняти бан за ID користувача.")
@app_commands.guild_only()
@app_commands.describe(user_id="ID користувача")
async def unban(interaction: Interaction, user_id: str) -> None:
    await interaction.response.defer()
    if not (
        user_id.isascii()
        and user_id.isdigit()
        and 17 <= len(user_id) <= 20
    ):
        await interaction.followup.send(
            "❌ Введи коректний Discord ID: від 17 до 20 цифр.", ephemeral=True
        )
        return
    if not interaction.user.guild_permissions.ban_members:
        await interaction.followup.send(
            "❌ У вас немає прав `Ban Members`.", ephemeral=True
        )
        return
    bot_member = interaction.guild.me
    if bot_member is None or not bot_member.guild_permissions.ban_members:
        await interaction.followup.send(
            "❌ Бот не має серверного права `Ban Members`.", ephemeral=True
        )
        return
    try:
        ban_entry = await interaction.guild.fetch_ban(discord.Object(id=int(user_id)))
        await interaction.guild.unban(ban_entry.user)
        await interaction.followup.send(
            f"✅ Бан знято у користувача {ban_entry.user} (ID: {user_id})",
            ephemeral=True,
        )
    except discord.NotFound:
        await interaction.followup.send("❌ Користувача з таким ID немає у списку банів.", ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send("❌ Бот не має прав зняти бан.", ephemeral=True)
    except discord.HTTPException:
        logging.exception("Discord API error while unbanning user")
        await interaction.followup.send("❌ Discord не зміг зняти бан. Спробуй ще раз.", ephemeral=True)


@bot.tree.command(name="userinfo", description="Інформація про користувача.")
@app_commands.guild_only()
@app_commands.describe(member="Користувач")
async def userinfo(interaction: Interaction, member: discord.Member | None = None) -> None:
    # Підтверджуємо interaction негайно, щоб Discord не показував
    # «Програма не відповідає», поки готується відповідь.
    await interaction.response.defer()
    logging.info(
        "Початок /userinfo: interaction_id=%s target_member_id=%s",
        interaction.id,
        member.id if member is not None else interaction.user.id,
    )
    target = member or interaction.user
    embed = discord.Embed(title="Інформація про користувача", color=discord.Color.green())
    embed.set_thumbnail(url=target.display_avatar.url)
    embed.add_field(name="ID", value=str(target.id), inline=False)
    embed.add_field(name="Ім'я", value=target.display_name, inline=False)
    embed.add_field(name="Акаунт створено", value=target.created_at.strftime("%Y-%m-%d %H:%M:%S"), inline=False)
    roles = ", ".join(role.mention for role in getattr(target, "roles", []) if role.name != "@everyone")
    if len(roles) > 1024:
        roles = roles[:1021] + "..."
    embed.add_field(name="Ролі", value=roles or "Немає", inline=False)
    joined_at = getattr(target, "joined_at", None)
    embed.add_field(
        name="Приєднався",
        value=joined_at.strftime("%Y-%m-%d %H:%M:%S") if joined_at else "Н/Д",
        inline=False,
    )
    await interaction.followup.send(embed=embed)
    logging.info("Команду /userinfo успішно виконано: interaction_id=%s", interaction.id)


@bot.tree.command(name="serverinfo", description="Інформація про сервер.")
@app_commands.guild_only()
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
async def avatar(interaction: Interaction, member: discord.User = None) -> None:
    member = member or interaction.user
    embed = discord.Embed(title=f"Аватар {member.display_name}", color=discord.Color.orange())
    embed.set_image(url=member.display_avatar.url)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="poll", description="Створити опитування.")
@app_commands.describe(question="Питання для опитування")
async def poll(interaction: Interaction, question: str) -> None:
    question = question.strip()
    if not question:
        await interaction.response.send_message(
            "❌ Введи текст питання для опитування.",
            ephemeral=True,
        )
        return
    if len(question) > 1900:
        await interaction.response.send_message(
            "❌ Питання має бути не довшим за 1900 символів.",
            ephemeral=True,
        )
        return

    # Підтверджуємо взаємодію одразу, щоб Discord не показував
    # «Програма не відповідає» під час створення опитування.
    await interaction.response.defer()

    try:
        message = await interaction.followup.send(
            f"📊 **Опитування:** {question}",
            wait=True,
        )
    except discord.HTTPException:
        logging.exception("Не вдалося надіслати повідомлення опитування")
        return

    try:
        await message.add_reaction("✅")
        await message.add_reaction("❌")
    except discord.HTTPException:
        logging.exception("Опитування створено, але не вдалося додати реакції")
        try:
            await interaction.followup.send(
                "⚠️ Опитування створено, але реакції не додалися. Перевір право бота «Додавати реакції».",
                ephemeral=True,
            )
        except discord.HTTPException:
            logging.exception("Не вдалося повідомити про помилку додавання реакцій")


# ---------- Запуск ----------
PORT = int(os.getenv("PORT", "10000"))
async def main() -> None:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("DISCORD_TOKEN is required")
    logging.info("Groq model: %s", GROQ_MODEL)
    health_runner = await start_health_server()
    try:
        await bot.start(token, reconnect=True)
    finally:
        await health_runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())