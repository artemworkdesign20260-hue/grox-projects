# Grox Builder — Discord-бот

## Що вміє бот

- Відповідає на slash-команди: `/ping`, `/help`, `/clear`, `/kick`, `/ban`, `/unban`, `/userinfo`, `/serverinfo`, `/avatar`, `/poll`.
- Відповідає через Groq AI у приватних повідомленнях, коли користувач згадує бота або відповідає на його повідомлення.
- Має HTTP health endpoint: `GET /`.

## Вимоги

- Python 3.12 або новіший.
- Залежності з `requirements.txt`.

## Змінні середовища

- `DISCORD_TOKEN` — обов'язковий токен Discord-бота.
- `GROQ_API_KEY` — ключ Groq для відповідей ШІ. Якщо його немає, slash-команди продовжують працювати, але відповіді ШІ недоступні.
- `GROQ_MODEL` — необов'язкова назва моделі Groq; типово `llama-3.3-70b-versatile`.
- `PORT` — необов'язковий порт HTTP-сервера; типово `10000`.

Не записуйте токени або ключі безпосередньо в код чи README. Задавайте їх у захищених змінних середовища Render.

## Запуск локально

```bash
python -m pip install -r requirements.txt
python main.py
```

## Налаштування Discord

У Discord Developer Portal увімкніть **Message Content Intent**, оскільки бот читає текст повідомлень для згадок, відповідей і приватних повідомлень. Запросіть бота на сервер лише з потрібними дозволами. Для адміністративних команд потрібні відповідні права користувача та права бота.

## Health check

`GET /` повертає JSON з полями `status`, `discord_ready`, `bot_id` та `guild_count`. Значення `status: ok` означає, що HTTP-процес відповідає; для готовності самого Discord-бота перевіряйте також `discord_ready: true`.

## Залежності

Дивіться точні версії пакетів у `requirements.txt`.
