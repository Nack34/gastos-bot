"""Telegram wiring: commands + free text → brain. Runs with long polling (no public URL needed)."""

from __future__ import annotations

import asyncio
import logging
import os

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from .brain import Brain, ClaudeBrain, OfflineBrain
from .storage import Storage
from .tools import Tools

HELP = (
    "Contame tus gastos como a un amigo y los anoto:\n"
    "• gasté 3.500 en el súper\n• 12k de nafta ayer\n"
    "Y preguntame: «¿cuánto gasté este mes en comida?», «dólar blue», «borrá el último».\n"
    "Comandos: /resumen /ultimos /deshacer"
)


def build_brain(tools: Tools) -> Brain:
    if os.environ.get("ANTHROPIC_API_KEY"):
        import anthropic

        return ClaudeBrain(anthropic.Anthropic(), tools, model=os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5"))
    logging.getLogger(__name__).warning("ANTHROPIC_API_KEY not set: using the offline keyword brain")
    return OfflineBrain(tools)


def build_application(token: str, brain: Brain, tools: Tools) -> Application:
    allowed = {int(x) for x in os.environ.get("ALLOWED_CHAT_IDS", "").split(",") if x.strip()}

    def permitted(update: Update) -> bool:
        # A personal bot: optionally only answer known chats, so strangers can't spend your API credits.
        return not allowed or update.effective_chat.id in allowed

    async def start(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        logging.getLogger(__name__).info("/start from chat %s", update.effective_chat.id)  # handy for ALLOWED_CHAT_IDS
        await update.message.reply_text(HELP)

    async def summary(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        if permitted(update):
            await update.message.reply_text(tools.run(update.effective_chat.id, "get_summary", {"period": "this_month"}))

    async def recent(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        if permitted(update):
            await update.message.reply_text(tools.run(update.effective_chat.id, "list_recent", {"limit": 10}))

    async def undo(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        if permitted(update):
            await update.message.reply_text(tools.run(update.effective_chat.id, "undo_last", {}))

    async def text(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        if not permitted(update):
            await update.message.reply_text("Este bot es privado.")
            return
        await update.effective_chat.send_action("typing")
        # The LLM call is blocking I/O: run it in a thread so the bot keeps serving other chats.
        answer = await asyncio.to_thread(brain.reply, update.effective_chat.id, update.message.text)
        await update.message.reply_text(answer)

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler(["start", "help", "ayuda"], start))
    app.add_handler(CommandHandler("resumen", summary))
    app.add_handler(CommandHandler("ultimos", recent))
    app.add_handler(CommandHandler("deshacer", undo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text))
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO logs include the bot token in URLs
    tools = Tools(Storage(os.environ.get("DB_PATH", "gastos.db")))
    build_application(os.environ["TELEGRAM_BOT_TOKEN"], build_brain(tools), tools).run_polling()


if __name__ == "__main__":
    main()
