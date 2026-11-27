from datetime import date
from types import SimpleNamespace

import httpx
from anthropic.types import Message, TextBlock, ToolUseBlock, Usage

from gastos_bot.brain import MAX_TOOL_ROUNDS, ClaudeBrain, OfflineBrain, guess_category
from gastos_bot.storage import Storage
from gastos_bot.tools import Tools

CHAT = 1


def tools():
    def api(_):
        return httpx.Response(200, json={"compra": 1000, "venta": 1050, "fechaActualizacion": "2026-11-20T10:00"})

    return Tools(Storage(), http=httpx.Client(transport=httpx.MockTransport(api)), today=lambda: date(2026, 11, 20))


def message(*blocks, stop="end_turn"):
    return Message(
        id="msg", type="message", role="assistant", model="claude-test", content=list(blocks),
        stop_reason=stop, stop_sequence=None, usage=Usage(input_tokens=1, output_tokens=1),
    )


class FakeClaude:
    """Plays back scripted responses and records every request, like the real messages API would receive it."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **request):
        self.requests.append(request)
        return self.responses.pop(0)


def test_tool_call_round_trip():
    client = FakeClaude(
        message(
            TextBlock(type="text", text="Lo anoto."),
            ToolUseBlock(type="tool_use", id="tu_1", name="add_expense",
                         input={"amount": 3500, "category": "supermercado", "description": "súper"}),
            stop="tool_use",
        ),
        message(TextBlock(type="text", text="Listo, anoté $3.500 en súper.")),
    )
    t = tools()
    brain = ClaudeBrain(client, t, model="claude-test")
    assert brain.reply(CHAT, "gasté 3500 en el súper") == "Listo, anoté $3.500 en súper."

    # The tool really ran…
    assert t.storage.totals(CHAT, date(2026, 11, 1), date(2026, 11, 30)) == {"supermercado": 350000}
    # …and its result went back to the model, tied to the tool_use id.
    second = client.requests[1]
    result = second["messages"][-1]["content"][0]
    assert result == {"type": "tool_result", "tool_use_id": "tu_1", "content": "Anotado: $3.500 en supermercado (súper), 20/11.", "is_error": False}
    assert "Hoy es 2026-11-20" in second["system"]
    assert {tool["name"] for tool in second["tools"]} >= {"add_expense", "get_summary", "get_dollar_rate"}


def test_tool_errors_are_reported_to_the_model_not_raised():
    client = FakeClaude(
        message(ToolUseBlock(type="tool_use", id="tu_1", name="add_expense",
                             input={"amount": -5, "category": "otros", "description": "x"}), stop="tool_use"),
        message(TextBlock(type="text", text="El monto tiene que ser positivo.")),
    )
    ClaudeBrain(client, tools()).reply(CHAT, "gasté -5")
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and "mayor a cero" in result["content"]


def test_remembers_previous_turns_with_tool_pairs_intact():
    client = FakeClaude(
        message(ToolUseBlock(type="tool_use", id="tu_1", name="get_dollar_rate", input={"kind": "blue"}), stop="tool_use"),
        message(TextBlock(type="text", text="El blue está a $1.050.")),
        message(TextBlock(type="text", text="Sí, el blue.")),
    )
    brain = ClaudeBrain(client, tools())
    brain.reply(CHAT, "dólar blue?")
    brain.reply(CHAT, "¿era el blue?")
    history = client.requests[2]["messages"]
    assert [m["role"] for m in history] == ["user", "assistant", "user", "assistant", "user"]
    assert history[0]["content"] == "dólar blue?" and history[-1]["content"] == "¿era el blue?"
    assert client.requests[2]["messages"] is not client.requests[0]["messages"]


def test_stops_after_too_many_tool_rounds():
    loop = [message(ToolUseBlock(type="tool_use", id=f"tu_{i}", name="list_recent", input={}), stop="tool_use")
            for i in range(MAX_TOOL_ROUNDS)]
    assert "Me trabé" in ClaudeBrain(FakeClaude(*loop), tools()).reply(CHAT, "?")


def test_offline_brain_understands_the_basics():
    brain = OfflineBrain(tools())
    assert brain.reply(CHAT, "gasté 3.500 en el súper") == "Anotado: $3.500 en supermercado (súper), 20/11."
    assert brain.reply(CHAT, "12k de nafta").startswith("Anotado: $12.000 en transporte")
    assert brain.reply(CHAT, "¿cuánto gasté este mes?").startswith("Gastos este mes: $15.500")
    assert brain.reply(CHAT, "resumen de transporte").startswith("Gastos este mes: $12.000")
    assert brain.reply(CHAT, "me equivoqué, borrá el último") == "Borré $12.000 en transporte (nafta)."
    assert brain.reply(CHAT, "a cuánto está el dólar?").startswith("Dólar blue: compra $1.000")
    assert brain.reply(CHAT, "dólar mep").startswith("Dólar bolsa")
    assert brain.reply(CHAT, "hola").startswith("No te entendí")


def test_guess_category():
    assert guess_category("gasté 2000 en la farmacia") == "salud"  # not "servicios" because of "gas"
    assert guess_category("cargué la SUBE") == "transporte"
    assert guess_category("pagué la luz") == "servicios"
    assert guess_category("algo raro") == "otros"
