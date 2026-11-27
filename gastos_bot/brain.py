"""Two interchangeable "brains" behind the same interface:

- ClaudeBrain: Claude with tool use (the model decides which tools to call and writes the reply).
- OfflineBrain: keyword rules, so the bot works (and is testable) without an API key.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict, deque
from typing import Any, Protocol

from .money import parse_amount
from .storage import CATEGORIES
from .tools import SCHEMAS, ToolError, Tools

log = logging.getLogger(__name__)


class Brain(Protocol):
    def reply(self, chat_id: int, text: str) -> str: ...


SYSTEM = """Sos un asistente de Telegram que ayuda a registrar gastos personales en pesos argentinos.
Hoy es {today}. Respondé en español rioplatense, breve (1 a 3 líneas), sin markdown.
- Si el usuario cuenta un gasto, registralo con add_expense eligiendo la categoría más razonable.
  Si falta el monto, preguntalo; no lo inventes.
- Para totales usá get_summary; para el dólar, get_dollar_rate; si dice que se equivocó, undo_last.
- Nunca inventes montos ni cotizaciones: salen de las herramientas.
- Si te piden algo que no tiene que ver con gastos o el dólar, decí amablemente que solo hacés eso."""

MAX_TOOL_ROUNDS = 5
HISTORY_TURNS = 6


class ClaudeBrain:
    def __init__(self, client: Any, tools: Tools, model: str = "claude-sonnet-5-5") -> None:
        self.client = client
        self.tools = tools
        self.model = model
        # Short memory per chat: whole turns (user text → … → final reply), so tool_use/tool_result pairs stay intact.
        self.history: dict[int, deque[list[dict]]] = defaultdict(lambda: deque(maxlen=HISTORY_TURNS))

    def reply(self, chat_id: int, text: str) -> str:
        turn: list[dict] = [{"role": "user", "content": text}]
        past = [message for previous in self.history[chat_id] for message in previous]
        for _ in range(MAX_TOOL_ROUNDS):
            response = self.client.messages.create(
                model=self.model,
                max_tokens=500,
                system=SYSTEM.format(today=self.tools.today().isoformat()),
                tools=SCHEMAS,
                messages=past + turn,
            )
            turn.append({"role": "assistant", "content": [block.model_dump() for block in response.content]})
            calls = [block for block in response.content if block.type == "tool_use"]
            if response.stop_reason != "tool_use" or not calls:
                answer = "".join(block.text for block in response.content if block.type == "text").strip()
                self.history[chat_id].append(turn)
                return answer or "Listo."
            results = []
            for call in calls:
                try:
                    output, is_error = self.tools.run(chat_id, call.name, dict(call.input)), False
                except (ToolError, TypeError) as exc:  # TypeError: the model sent wrong arguments
                    output, is_error = str(exc), True
                log.info("tool %s(%s) -> %s", call.name, call.input, output)
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": output, "is_error": is_error})
            turn.append({"role": "user", "content": results})
        return "Me trabé procesando eso. ¿Lo podés decir de otra forma?"


CATEGORY_WORDS = {
    "supermercado": ["super", "súper", "chino", "almacén", "almacen", "verdulería", "verduleria", "carnicería", "carniceria"],
    "comida": ["almuerzo", "cena", "pizza", "empanadas", "café", "cafe", "delivery", "comida", "birra", "helado"],
    "transporte": ["sube", "colectivo", "bondi", "uber", "taxi", "nafta", "tren", "peaje", "estacionamiento"],
    "servicios": ["luz", "gas", "agua", "internet", "celular", "expensas", "alquiler", "netflix", "spotify"],
    "salud": ["farmacia", "remedio", "médico", "medico", "dentista", "prepaga", "obra social"],
    "ocio": ["cine", "recital", "teatro", "juego", "salida", "boliche"],
    "ropa": ["ropa", "zapatillas", "remera", "pantalón", "pantalon", "campera"],
    "hogar": ["ferretería", "ferreteria", "mueble", "limpieza", "bazar"],
}


def guess_category(text: str) -> str:
    lower = text.lower()
    for category in CATEGORIES:  # the category named outright ("resumen de transporte")
        if category != "otros" and re.search(rf"\b{category}\b", lower):
            return category
    for category, words in CATEGORY_WORDS.items():
        # Whole words (plurals allowed): "gas" must not match "gasté".
        if any(re.search(rf"\b{re.escape(word)}(s|es)?\b", lower) for word in words):
            return category
    return "otros"


class OfflineBrain:
    """Good enough for "gasté 3500 en el súper", "resumen del mes", "dólar blue", "borrá el último"."""

    def __init__(self, tools: Tools) -> None:
        self.tools = tools

    def reply(self, chat_id: int, text: str) -> str:
        lower = text.lower()
        try:
            if re.search(r"\bd[oó]lar", lower):
                kind = next((k for k in ("oficial", "bolsa", "tarjeta") if k in lower or (k == "bolsa" and "mep" in lower)), "blue")
                return self.tools.run(chat_id, "get_dollar_rate", {"kind": kind})
            if re.search(r"\b(borr[aá]|deshac[eé]|me equivoqu[eé])", lower):
                return self.tools.run(chat_id, "undo_last", {})
            if re.search(r"\b(resumen|cu[aá]nto gast[eé]|total)", lower):
                period = "today" if "hoy" in lower else "this_week" if "semana" in lower else "last_month" if "pasado" in lower else "this_month"
                category = guess_category(lower)
                args = {"period": period} | ({"category": category} if category != "otros" else {})
                return self.tools.run(chat_id, "get_summary", args)
            if re.search(r"\b([uú]ltimos|lista)", lower):
                return self.tools.run(chat_id, "list_recent", {"limit": 5})
            amount = parse_amount(text)
            if amount:
                description = re.sub(r"(gast[eé]|pagu[eé]|compr[eé]|\$?\s*\d[\d.,]*\s*(k|mil|lucas?)?|\ben\b|\bde\b|\bel\b|\bla\b)", " ", lower)
                description = re.sub(r"\s+", " ", description).strip() or "gasto"
                return self.tools.run(
                    chat_id, "add_expense", {"amount": amount / 100, "category": guess_category(text), "description": description}
                )
        except ToolError as exc:
            return str(exc)
        return 'No te entendí. Probá con "gasté 3500 en el súper", "resumen del mes" o "dólar blue".'
