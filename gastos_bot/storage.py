"""Expenses per Telegram chat, in SQLite. Amounts in centavos (integers), never floats."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime

CATEGORIES = ["comida", "supermercado", "transporte", "servicios", "salud", "ocio", "ropa", "hogar", "otros"]


@dataclass
class Expense:
    id: int
    amount_cents: int
    category: str
    description: str
    spent_on: date


class Storage:
    def __init__(self, path: str = ":memory:") -> None:
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                spent_on TEXT NOT NULL,
                created_at TEXT NOT NULL
            )"""
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS by_chat_date ON expenses (chat_id, spent_on)")

    def add(self, chat_id: int, amount_cents: int, category: str, description: str, spent_on: date) -> Expense:
        if category not in CATEGORIES:
            category = "otros"
        cur = self.db.execute(
            "INSERT INTO expenses (chat_id, amount_cents, category, description, spent_on, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (chat_id, amount_cents, category, description.strip()[:120], spent_on.isoformat(), datetime.now(UTC).isoformat()),
        )
        self.db.commit()
        return Expense(cur.lastrowid, amount_cents, category, description.strip()[:120], spent_on)

    def delete_last(self, chat_id: int) -> Expense | None:
        row = self.db.execute(
            "SELECT id, amount_cents, category, description, spent_on FROM expenses WHERE chat_id = ? ORDER BY id DESC LIMIT 1",
            (chat_id,),
        ).fetchone()
        if not row:
            return None
        self.db.execute("DELETE FROM expenses WHERE id = ?", (row[0],))
        self.db.commit()
        return Expense(row[0], row[1], row[2], row[3], date.fromisoformat(row[4]))

    def totals(self, chat_id: int, start: date, end: date) -> dict[str, int]:
        """Total per category between two dates, inclusive."""
        rows = self.db.execute(
            "SELECT category, SUM(amount_cents) FROM expenses WHERE chat_id = ? AND spent_on BETWEEN ? AND ? "
            "GROUP BY category ORDER BY SUM(amount_cents) DESC",
            (chat_id, start.isoformat(), end.isoformat()),
        ).fetchall()
        return dict(rows)

    def recent(self, chat_id: int, limit: int = 5) -> list[Expense]:
        rows = self.db.execute(
            "SELECT id, amount_cents, category, description, spent_on FROM expenses WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
            (chat_id, limit),
        ).fetchall()
        return [Expense(r[0], r[1], r[2], r[3], date.fromisoformat(r[4])) for r in rows]
