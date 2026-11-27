from datetime import UTC, date

import httpx
import pytest

from gastos_bot.money import parse_amount, pesos
from gastos_bot.storage import Storage
from gastos_bot.tools import ToolError, Tools, period_range

TODAY = date(2026, 11, 20)  # a Friday
CHAT = 42


def make_tools(handler=None):
    transport = httpx.MockTransport(handler or (lambda request: httpx.Response(500)))
    return Tools(Storage(), http=httpx.Client(transport=transport), today=lambda: TODAY)


@pytest.mark.parametrize(
    ("text", "cents"),
    [("3500", 350000), ("$3.500", 350000), ("3.500,50", 350050), ("12k de nafta", 1200000), ("1,5 lucas", 150000),
     ("1.250.000", 125000000), ("gasté 980 en el chino", 98000), ("nada", None), ("0", None)],
)
def test_parse_amount_like_people_type_it(text, cents):
    assert parse_amount(text) == cents


def test_pesos_uses_argentine_format():
    assert pesos(12345678) == "$123.456,78"
    assert pesos(350000) == "$3.500"


def test_periods():
    assert period_range("this_week", TODAY) == (date(2026, 11, 16), TODAY)
    assert period_range("last_month", TODAY) == (date(2026, 10, 1), date(2026, 10, 31))
    assert period_range("this_month", TODAY) == (date(2026, 11, 1), TODAY)


def test_add_summarise_list_and_undo():
    tools = make_tools()
    assert tools.run(CHAT, "add_expense", {"amount": 3500, "category": "supermercado", "description": "súper"}) == (
        "Anotado: $3.500 en supermercado (súper), 20/11."
    )
    tools.run(CHAT, "add_expense", {"amount": 12000.5, "category": "transporte", "description": "nafta", "date": "2026-11-19"})
    tools.run(CHAT, "add_expense", {"amount": 900, "category": "comida", "description": "café", "date": "2026-10-30"})
    tools.run(99, "add_expense", {"amount": 1, "category": "comida", "description": "otro chat"})

    month = tools.run(CHAT, "get_summary", {"period": "this_month"})
    assert month.splitlines() == ["Gastos este mes: $15.500,50", "• transporte: $12.000,50", "• supermercado: $3.500"]
    assert tools.run(CHAT, "get_summary", {"period": "last_month", "category": "comida"}).startswith("Gastos el mes pasado: $900")
    assert tools.run(CHAT, "get_summary", {"period": "today", "category": "salud"}) == "No hay gastos hoy en salud."
    assert "nafta" in tools.run(CHAT, "list_recent", {"limit": 2})
    assert tools.run(CHAT, "undo_last", {}) == "Borré $900 en comida (café)."
    assert tools.run(7, "undo_last", {}) == "No hay nada para borrar."


def test_unknown_category_falls_back_to_otros():
    tools = make_tools()
    assert "en otros" in tools.run(CHAT, "add_expense", {"amount": 10, "category": "criptos", "description": "x"})


@pytest.mark.parametrize(
    ("args", "message"),
    [({"amount": 0}, "mayor a cero"), ({"amount": 10, "date": "2026-12-01"}, "futuro"), ({"amount": 10, "date": "ayer"}, "Fecha inválida")],
)
def test_add_expense_validation(args, message):
    with pytest.raises(ToolError, match=message):
        make_tools().run(CHAT, "add_expense", {"category": "otros", "description": "x"} | args)


def test_unknown_tool():
    with pytest.raises(ToolError):
        make_tools().run(CHAT, "transfer_money", {})


def test_dollar_rate_from_the_api_and_when_it_is_down():
    def api(request: httpx.Request):
        assert request.url.path == "/v1/dolares/blue"
        return httpx.Response(200, json={"compra": 1405, "venta": 1425, "fechaActualizacion": "2026-11-20T14:57:00.000Z"})

    assert make_tools(api).run(CHAT, "get_dollar_rate", {"kind": "blue"}) == (
        "Dólar blue: compra $1.405 · venta $1.425 (actualizado 2026-11-20 14:57)"
    )
    with pytest.raises(ToolError, match="No pude consultar"):
        make_tools().run(CHAT, "get_dollar_rate", {"kind": "blue"})


def test_today_is_the_users_day_not_the_servers(monkeypatch):
    from datetime import datetime

    import gastos_bot.tools as module

    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            # 01:30 UTC on Nov 21 is still 22:30 on Nov 20 in Buenos Aires (UTC-3).
            return datetime(2026, 11, 21, 1, 30, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(module, "datetime", Fixed)
    assert module.local_today() == date(2026, 11, 20)
