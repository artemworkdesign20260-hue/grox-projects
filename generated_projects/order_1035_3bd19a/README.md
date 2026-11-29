# Discord Bot with Health Check

## Опис
Простий Discord‑бот, написаний на Python, який підтримує два slash‑команди:

- `/hello` – надсилає привітальне повідомлення **«Привіт! Бот працює»**.  
- `/ping` – повертає поточну затримку (latency) бота у мілісекундах.

Бот одночасно запускає HTTP‑endpoint `GET /`, який повертає стан сервісу у вигляді JSON:
```json
{
  "status": "ok",
  "discord_ready": true|false
}
```
`discord_ready` стає `true` лише після успішного підключення бота до Discord‑gateway.

## Встановлення

1. **Клонувати репозиторій**  
   ```bash
   git clone <repo-url>
   cd <repo-directory>
   ```

2. **Створити та активувати віртуальне середовище** (рекомендовано)  
   ```bash
   python -m venv venv
   # Linux/macOS
   source venv/bin/activate
   # Windows
   venv\Scripts\activate
   ```

3. **Встановити залежності**  
   ```bash
   pip install -r requirements.txt
   ```

## Налаштування змінних середовища

- **DISCORD_TOKEN** – токен вашого Discord‑бота.  
- **PORT** (необов’язково) – порт, на якому працюватиме health‑endpoint (за замовчуванням `8000`).

### Приклад (Linux/macOS)

```bash
export DISCORD_TOKEN=YOUR_BOT_TOKEN
export PORT=8080   # за бажанням
```

### Приклад (Windows CMD)

```cmd
set DISCORD_TOKEN=YOUR_BOT_TOKEN
set PORT=8080
```

## Запуск

```bash
python main.py
```

Після успішного підключення в консолі з’явиться повідомлення типу:

```
INFO:root:Logged in as BotName#1234 (ID: 123456789012345678)
INFO:root:Health endpoint listening on http://0.0.0.0:8000/
```

Тепер у вашому Discord‑сервері можна користуватись командами:

- `/hello` → «Привіт! Бот працює»  
- `/ping` → «Pong! 42 ms» (значення змінюється)

Перевірити стан сервісу можна запитом:

```bash
curl http://localhost:8000/
```

Очікуваний відповідь:

```json
{
  "status": "ok",
  "discord_ready": true
}
```

## Додаткова інформація

- Якщо змінна `DISCORD_TOKEN` не задана, скрипт виведе зрозуміле повідомлення про помилку і завершить роботу.  
- У коді не зберігаються жодні секрети — токен читається лише з environment variable.  
- Для роботи потрібен Python 3.8+.

## Ліцензія
Цей проєкт розповсюджується під ліцензією MIT.