# gastos-bot — a Telegram bot that keeps your expenses, powered by Claude

Tell it what you spent the way you'd tell a friend, and it files the expense. Ask how much you spent this month, or what the blue dollar is at. The bot talks Rioplatense Spanish; the code and docs are in English.

An illustrative conversation with Claude enabled (the offline mode handles one expense per message):

```
Vos:  gasté 3.500 en el súper y 12k de nafta ayer
Bot:  Anotado: $3.500 en supermercado y $12.000 en transporte (19/11).
Vos:  ¿cuánto llevo gastado este mes en transporte?
Bot:  Gastos este mes: $12.000 • transporte: $12.000
Vos:  ¿a cuánto está el blue?
Bot:  Dólar blue: compra $1.405 · venta $1.425
Vos:  me equivoqué, borrá el último
Bot:  Borré $12.000 en transporte (nafta).
```

## How it works

```mermaid
flowchart LR
    tg([Telegram]) -- message --> app[python-telegram-bot]
    app --> brain{Brain}
    brain -- "ANTHROPIC_API_KEY set" --> claude[Claude + tool use]
    brain -- otherwise --> rules[Keyword rules]
    claude -- tool calls --> tools[Tools]
    rules --> tools
    tools --> db[(SQLite)]
    tools --> dolar[dolarapi.com]
```

- **Claude with tool use.** The model gets five tools as JSON schemas: `add_expense`, `get_summary`, `list_recent`, `undo_last` and `get_dollar_rate`. It decides which to call, the bot runs them and sends the results back, and the loop continues until the model answers in text (at most 5 rounds). The model never makes up amounts or exchange rates: those come from the tools.
- **Tool errors go back to the model as `is_error`.** Examples: a negative amount, a future date, the dollar API being down. The model explains the problem to the user instead of the bot crashing.
- **Short memory per chat.** The last 6 turns are kept *whole*, so tool calls and their results stay paired, as the API requires. That makes follow-ups like "¿y el mes pasado?" work.
- **Works without an API key.** An offline keyword "brain" with the same interface handles the common phrases. It is also what makes the bot easy to test.
- **Money and dates:**
  - money is stored in centavos and formatted the Argentine way (`$123.456,78`);
  - amounts are parsed as people type them: `3.500`, `3.500,50`, `12k`, `1,5 lucas`;
  - "today" is the **user's** day in Buenos Aires, not the server's. A bot hosted in UTC would otherwise file a 22:00 expense under tomorrow.
- **Private by default:**
  - `ALLOWED_CHAT_IDS` stops strangers from spending your API credits;
  - httpx request logging is silenced, because Telegram URLs contain the bot token.
- **Non-blocking.** The LLM call runs in a thread, so one slow answer doesn't hold up other chats.

## Run it

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy the token.
2. Set up the environment and start the bot:

```bash
cp .env.example .env                   # TELEGRAM_BOT_TOKEN, optionally ANTHROPIC_API_KEY
pip install -r requirements.txt
set -a && . ./.env && set +a
python -m gastos_bot                   # long polling: no public URL or webhook needed
```

With Docker: `docker build -t gastos-bot . && docker run --env-file .env -v gastos:/data gastos-bot`.

Commands: `/start`, `/resumen` (this month), `/ultimos`, `/deshacer`. Anything else is free text.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

28 tests, with no Telegram token or API key needed.

- **Tools:**
  - amount parsing for the Argentine formats;
  - pesos formatting;
  - week and month ranges;
  - add, summary, undo and list, kept separate per chat;
  - validation;
  - the dollar rate through a mocked HTTP transport, and when the API is down;
  - the Buenos Aires "today".
- **Claude loop**, against a fake client that returns real `anthropic` SDK types:
  - the tool runs and its result is sent back with the right `tool_use_id`;
  - errors are sent back as `is_error`;
  - the memory keeps tool pairs intact;
  - the loop stops after too many rounds.
- **Offline brain:** the everyday phrases, plus category guessing ("gas" must not match "gasté").
- **Telegram handlers:**
  - free text is answered;
  - the commands work;
  - strangers are turned away;
  - `/start` shows the help.

## License

MIT
