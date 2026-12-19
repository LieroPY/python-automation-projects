"""SQLite persistence layer for users, balances, and creative orders."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class BotDatabase:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    full_name TEXT,
                    balance REAL NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    vertical_id TEXT NOT NULL,
                    vertical_label TEXT NOT NULL,
                    format_id TEXT NOT NULL,
                    format_label TEXT NOT NULL,
                    country_language TEXT NOT NULL,
                    traffic_source TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    creative_size TEXT NOT NULL,
                    ad_text TEXT NOT NULL,
                    examples_json TEXT NOT NULL DEFAULT '[]',
                    comments TEXT NOT NULL DEFAULT '',
                    unit_price REAL NOT NULL,
                    total_amount REAL NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'USD',
                    status TEXT NOT NULL DEFAULT 'awaiting_payment',
                    payment_method TEXT,
                    payment_url TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                );

                CREATE TABLE IF NOT EXISTS balance_transactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    order_id INTEGER,
                    amount REAL NOT NULL,
                    tx_type TEXT NOT NULL,
                    description TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                );
                """
            )
            conn.commit()

    def upsert_user(self, user_id: int, username: str | None, full_name: str | None) -> dict[str, Any]:
        now = _utc_now_iso()
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO users (user_id, username, full_name, balance, created_at, updated_at)
                VALUES (?, ?, ?, 0.0, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    full_name = excluded.full_name,
                    updated_at = excluded.updated_at
                """,
                (user_id, username or "", full_name or "", now, now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return dict(row)

    def get_balance(self, user_id: int) -> float:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return round(float(row["balance"]), 2) if row else 0.0

    def credit_balance(
        self,
        user_id: int,
        amount: float,
        description: str = "Пополнение баланса",
    ) -> float:
        if amount <= 0:
            raise ValueError("Credit amount must be positive")
        now = _utc_now_iso()
        with closing(self._connect()) as conn:
            conn.execute(
                """
                UPDATE users
                SET balance = ROUND(balance + ?, 2), updated_at = ?
                WHERE user_id = ?
                """,
                (round(amount, 2), now, user_id),
            )
            conn.execute(
                """
                INSERT INTO balance_transactions (user_id, order_id, amount, tx_type, description, created_at)
                VALUES (?, NULL, ?, 'credit', ?, ?)
                """,
                (user_id, round(amount, 2), description, now),
            )
            conn.commit()
            row = conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return round(float(row["balance"]), 2)

    def create_order(
        self,
        *,
        user_id: int,
        vertical_id: str,
        vertical_label: str,
        format_id: str,
        format_label: str,
        country_language: str,
        traffic_source: str,
        quantity: int,
        creative_size: str,
        ad_text: str,
        examples: list[dict[str, str]],
        comments: str,
        unit_price: float,
        total_amount: float,
        currency: str = "USD",
    ) -> dict[str, Any]:
        now = _utc_now_iso()
        with closing(self._connect()) as conn:
            cursor = conn.execute(
                """
                INSERT INTO orders (
                    user_id, vertical_id, vertical_label, format_id, format_label,
                    country_language, traffic_source, quantity, creative_size,
                    ad_text, examples_json, comments, unit_price, total_amount,
                    currency, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'awaiting_payment', ?, ?)
                """,
                (
                    user_id,
                    vertical_id,
                    vertical_label,
                    format_id,
                    format_label,
                    country_language,
                    traffic_source,
                    quantity,
                    creative_size,
                    ad_text,
                    json.dumps(examples, ensure_ascii=False),
                    comments,
                    round(unit_price, 2),
                    round(total_amount, 2),
                    currency,
                    now,
                    now,
                ),
            )
            order_id = cursor.lastrowid
            conn.commit()
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            return self._row_to_order(row)

    def pay_order_from_balance(self, order_id: int, user_id: int) -> tuple[bool, dict[str, Any] | None, float]:
        now = _utc_now_iso()
        with closing(self._connect()) as conn:
            order_row = conn.execute(
                "SELECT * FROM orders WHERE id = ? AND user_id = ?",
                (order_id, user_id),
            ).fetchone()
            if not order_row:
                return False, None, self.get_balance(user_id)
            if order_row["status"] == "paid":
                bal_row = conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)).fetchone()
                return True, self._row_to_order(order_row), round(float(bal_row["balance"]), 2)

            amount = round(float(order_row["total_amount"]), 2)
            bal_row = conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)).fetchone()
            current_balance = round(float(bal_row["balance"]), 2) if bal_row else 0.0
            if current_balance < amount:
                return False, self._row_to_order(order_row), current_balance

            conn.execute(
                "UPDATE users SET balance = ROUND(balance - ?, 2), updated_at = ? WHERE user_id = ?",
                (amount, now, user_id),
            )
            conn.execute(
                """
                UPDATE orders
                SET status = 'paid', payment_method = 'balance', updated_at = ?
                WHERE id = ?
                """,
                (now, order_id),
            )
            conn.execute(
                """
                INSERT INTO balance_transactions (user_id, order_id, amount, tx_type, description, created_at)
                VALUES (?, ?, ?, 'debit', ?, ?)
                """,
                (user_id, order_id, -amount, f"Оплата заказа #{order_id}", now),
            )
            conn.commit()
            updated_order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            updated_balance = conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return True, self._row_to_order(updated_order), round(float(updated_balance["balance"]), 2)

    def set_order_payment_url(self, order_id: int, payment_url: str, payment_method: str = "webhook") -> dict[str, Any]:
        now = _utc_now_iso()
        with closing(self._connect()) as conn:
            conn.execute(
                """
                UPDATE orders
                SET payment_url = ?, payment_method = ?, updated_at = ?
                WHERE id = ?
                """,
                (payment_url, payment_method, now, order_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            return self._row_to_order(row)

    def update_order_status(self, order_id: int, status: str) -> dict[str, Any] | None:
        now = _utc_now_iso()
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE orders SET status = ?, updated_at = ? WHERE id = ?",
                (status, now, order_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            return self._row_to_order(row) if row else None

    def get_order(self, order_id: int) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            return self._row_to_order(row) if row else None

    def get_user_orders(self, user_id: int, limit: int = 10) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
            return [self._row_to_order(row) for row in rows]

    def get_recent_orders(self, limit: int = 15) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT o.*, u.username AS client_username, u.full_name AS client_full_name
                FROM orders o
                LEFT JOIN users u ON u.user_id = o.user_id
                ORDER BY o.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [self._row_to_order(row) for row in rows]

    @staticmethod
    def _row_to_order(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["examples"] = json.loads(data.pop("examples_json", "[]"))
        return data
