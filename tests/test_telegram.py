from unittest.mock import AsyncMock, MagicMock

import pytest
from telegram.ext import CommandHandler, MessageHandler

from gastos_bot.brain import OfflineBrain
from gastos_bot.storage import Storage
from gastos_bot.telegram_app import build_application
from gastos_bot.tools import Tools


def update(chat_id: int, text: str):
    upd = MagicMock()
    upd.effective_chat.id = chat_id
    upd.effective_chat.send_action = AsyncMock()
    upd.message.text = text
    upd.message.reply_text = AsyncMock()
    return upd


def handlers(app):
    found = {}
    for handler in app.handlers[0]:
        if isinstance(handler, CommandHandler):
            for command in handler.commands:
                found[command] = handler.callback
        elif isinstance(handler, MessageHandler):
            found["text"] = handler.callback
    return found


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("ALLOWED_CHAT_IDS", "100")
    tools = Tools(Storage())
    return handlers(build_application("123:TEST", OfflineBrain(tools), tools))


async def test_free_text_goes_through_the_brain_and_commands_work(app):
    msg = update(100, "gasté 2000 en la farmacia")
    await app["text"](msg, None)
    msg.effective_chat.send_action.assert_awaited_with("typing")
    assert msg.message.reply_text.await_args.args[0].startswith("Anotado: $2.000 en salud (farmacia)")

    summary = update(100, "/resumen")
    await app["resumen"](summary, None)
    assert summary.message.reply_text.await_args.args[0].startswith("Gastos este mes: $2.000")

    undo = update(100, "/deshacer")
    await app["deshacer"](undo, None)
    assert undo.message.reply_text.await_args.args[0].startswith("Borré $2.000")


async def test_strangers_are_turned_away(app):
    msg = update(555, "gasté 100")
    await app["text"](msg, None)
    msg.message.reply_text.assert_awaited_with("Este bot es privado.")


async def test_start_shows_help(app):
    msg = update(555, "/start")
    await app["start"](msg, None)
    assert "gasté 3.500 en el súper" in msg.message.reply_text.await_args.args[0]
