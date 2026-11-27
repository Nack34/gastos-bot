"""The bot's tools: JSON schemas the LLM sees, plus the Python that runs them."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from .money import pesos
from .storage import CATEGORIES, Storage

DOLAR_API = "https://dolarapi.com/v1/dolares"

SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "add_expense",
        "description": "Registra un gasto del usuario.",
        "input_schema": {
            "type": "object",
            "properties": {
                "amount": {"type": "number", "description": "Monto en pesos argentinos, > 0"},
                "category": {"type": "string", "enum": CATEGORIES},
                "description": {"type": "string", "description": "Qué se compró, en pocas palabras"},
                "date": {"type": "string", "description": "YYYY-MM-DD; omitir si fue hoy"},
            },
            "required": ["amount", "category", "description"],
        },
    },
    {
        "name": "get_summary",
        "description": "Total gastado en un período, por categoría.",
        "input_schema": {
            "type": "object",
            "properties": {
                "period": {"type": "string", "enum": ["today", "this_week", "this_month", "last_month"]},
                "category": {"type": "string", "enum": CATEGORIES, "description": "Opcional: una sola categoría"},
            },
            "required": ["period"],
        },
    },
    {
        "name": "list_recent",
        "description": "Los últimos gastos registrados.",
        "input_schema": {"type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 20}}},
    },
    {
        "name": "undo_last",
        "description": "Borra el último gasto registrado (cuando el usuario se equivocó).",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_dollar_rate",
        "description": "Cotización actual del dólar en Argentina.",
        "input_schema": {
            "type": "object",
            "properties": {"kind": {"type": "string", "enum": ["oficial", "blue", "bolsa", "tarjeta"]}},
            "required": ["kind"],
        },
    },
]

PERIOD_NAMES = {"today": "hoy", "this_week": "esta semana", "this_month": "este mes", "last_month": "el mes pasado"}


def period_range(period: str, today: date) -> tuple[date, date]:
    if period == "today":
        return today, today
    if period == "this_week":
        return today - timedelta(days=today.weekday()), today
    first = today.replace(day=1)
    if period == "last_month":
        last_end = first - timedelta(days=1)
        return last_end.replace(day=1), last_end
    return first, today


def local_today() -> date:
    """"Today" for the user, not the server: a bot hosted in UTC would otherwise file
    a 22:00 expense in Buenos Aires under tomorrow."""
    return datetime.now(ZoneInfo(os.environ.get("TZ_NAME", "America/Argentina/Buenos_Aires"))).date()


class ToolError(Exception):
    """A problem the user should hear about (bad input, service down); not a crash."""


class Tools:
    def __init__(self, storage: Storage, http: httpx.Client | None = None, today=local_today) -> None:
        self.storage = storage
        self.http = http or httpx.Client(timeout=5)
        self.today = today

    def run(self, chat_id: int, name: str, args: dict[str, Any]) -> str:
        """Executes one tool call and returns a short text result for the model (or the user)."""
        handler = getattr(self, f"_{name}", None)
        if name not in {s["name"] for s in SCHEMAS} or handler is None:
            raise ToolError(f"Herramienta desconocida: {name}")
        return handler(chat_id, **args)

    def _add_expense(self, chat_id: int, amount: float, category: str, description: str, date: str | None = None) -> str:
        cents = round(float(amount) * 100)
        if cents <= 0 or cents > 100_000_000_00:
            raise ToolError("El monto tiene que ser mayor a cero (y razonable).")
        spent_on = self.today()
        if date:
            try:
                spent_on = type(spent_on).fromisoformat(date)
            except ValueError as exc:
                raise ToolError("Fecha inválida, usá AAAA-MM-DD.") from exc
            if spent_on > self.today():
                raise ToolError("No se pueden registrar gastos en el futuro.")
        expense = self.storage.add(chat_id, cents, category, description, spent_on)
        return f"Anotado: {pesos(expense.amount_cents)} en {expense.category} ({expense.description}), {expense.spent_on:%d/%m}."

    def _get_summary(self, chat_id: int, period: str, category: str | None = None) -> str:
        if period not in PERIOD_NAMES:
            raise ToolError("Período inválido.")
        start, end = period_range(period, self.today())
        totals = self.storage.totals(chat_id, start, end)
        if category:
            totals = {category: totals.get(category, 0)}
        total = sum(totals.values())
        if total == 0:
            return f"No hay gastos {PERIOD_NAMES[period]}" + (f" en {category}." if category else ".")
        lines = [f"• {cat}: {pesos(cents)}" for cat, cents in totals.items() if cents]
        return f"Gastos {PERIOD_NAMES[period]}: {pesos(total)}\n" + "\n".join(lines)

    def _list_recent(self, chat_id: int, limit: int = 5) -> str:
        items = self.storage.recent(chat_id, max(1, min(int(limit), 20)))
        if not items:
            return "Todavía no registraste gastos."
        return "\n".join(f"• {e.spent_on:%d/%m} {pesos(e.amount_cents)} {e.category} — {e.description}" for e in items)

    def _undo_last(self, chat_id: int) -> str:
        removed = self.storage.delete_last(chat_id)
        if not removed:
            return "No hay nada para borrar."
        return f"Borré {pesos(removed.amount_cents)} en {removed.category} ({removed.description})."

    def _get_dollar_rate(self, chat_id: int, kind: str) -> str:
        if kind not in {"oficial", "blue", "bolsa", "tarjeta"}:
            raise ToolError("Tipo de dólar inválido.")
        try:
            res = self.http.get(f"{DOLAR_API}/{kind}")
            res.raise_for_status()
            data = res.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ToolError("No pude consultar la cotización ahora, probá en un rato.") from exc
        buy = f"compra {pesos(round(data['compra'] * 100))} · " if data.get("compra") else ""
        return f"Dólar {kind}: {buy}venta {pesos(round(data['venta'] * 100))} (actualizado {data.get('fechaActualizacion', '')[:16].replace('T', ' ')})"
