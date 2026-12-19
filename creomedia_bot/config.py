"""Configuration and pricing catalog loader."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CATALOG_PATH = BASE_DIR / "catalog.json"
DEFAULT_DB_PATH = BASE_DIR / "data" / "creomedia.sqlite3"


@dataclass(frozen=True)
class Settings:
    bot_token: str
    manager_chat_id: int | None
    manager_username: str
    db_path: Path
    catalog_path: Path
    make_webhook_url: str | None
    topup_webhook_url: str | None
    payment_provider_name: str
    wallets: list[dict[str, str]]
    openai_api_key: str | None
    auto_send_to_client: bool


def _load_dotenv_if_present() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    env_path = BASE_DIR / ".env"
    if env_path.exists():
        load_dotenv(env_path)


def _load_wallets_from_env() -> list[dict[str, str]]:
    wallet_defs = [
        ("trc20", "USDT (TRC-20)", "WALLET_USDT_TRC20"),
        ("ton", "TON / USDT (TON)", "WALLET_TON"),
        ("evm", "USDT (BEP-20 / ERC-20)", "WALLET_USDT_EVM"),
        ("btc", "Bitcoin (BTC)", "WALLET_BTC"),
    ]
    wallets: list[dict[str, str]] = []
    for wallet_id, label, env_key in wallet_defs:
        address = os.getenv(env_key, "").strip()
        if address:
            wallets.append({"id": wallet_id, "label": label, "address": address})
    return wallets


def load_settings() -> Settings:
    _load_dotenv_if_present()
    raw_manager_id = os.getenv("MANAGER_CHAT_ID", "").strip()
    manager_chat_id: int | None = None
    if raw_manager_id:
        try:
            manager_chat_id = int(raw_manager_id)
        except ValueError as exc:
            raise ValueError("MANAGER_CHAT_ID must be a valid integer Telegram chat ID") from exc

    db_env = os.getenv("BOT_DB_PATH", "").strip()
    catalog_env = os.getenv("BOT_CATALOG_PATH", "").strip()

    return Settings(
        bot_token=os.getenv("BOT_TOKEN", "").strip(),
        manager_chat_id=manager_chat_id,
        manager_username=os.getenv("MANAGER_USERNAME", "@manager").strip() or "@manager",
        db_path=Path(db_env) if db_env else DEFAULT_DB_PATH,
        catalog_path=Path(catalog_env) if catalog_env else DEFAULT_CATALOG_PATH,
        make_webhook_url=os.getenv("MAKE_WEBHOOK_URL", "").strip() or None,
        topup_webhook_url=os.getenv("TOPUP_WEBHOOK_URL", "").strip() or None,
        payment_provider_name=os.getenv("PAYMENT_PROVIDER_NAME", "Онлайн-оплата").strip() or "Онлайн-оплата",
        wallets=_load_wallets_from_env(),
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip() or None,
        auto_send_to_client=os.getenv("AUTO_SEND_TO_CLIENT", "false").strip().lower() in {"1", "true", "yes"},
    )


class Catalog:
    """Loads verticals, formats, and deterministic prices from catalog.json."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.currency: str = str(data.get("currency", "USD"))
        self.currency_symbol: str = str(data.get("currency_symbol", "$"))
        self.verticals: list[dict[str, str]] = [
            {"id": str(item["id"]), "label": str(item["label"])}
            for item in data.get("verticals", [])
        ]
        self.formats: list[dict[str, Any]] = [
            {
                "id": str(item["id"]),
                "label": str(item["label"]),
                "price": float(item["price"]),
            }
            for item in data.get("formats", [])
        ]
        self._overrides: dict[str, dict[str, float]] = {
            str(v_id): {str(f_id): float(price) for f_id, price in f_map.items()}
            for v_id, f_map in data.get("vertical_price_overrides", {}).items()
        }
        self._vertical_map = {item["id"]: item for item in self.verticals}
        self._format_map = {item["id"]: item for item in self.formats}

    @classmethod
    def from_file(cls, path: Path = DEFAULT_CATALOG_PATH) -> Catalog:
        with path.open("r", encoding="utf-8") as fh:
            return cls(json.load(fh))

    def get_vertical_label(self, vertical_id: str) -> str:
        item = self._vertical_map.get(vertical_id)
        if not item:
            raise KeyError(f"Unknown vertical_id: {vertical_id}")
        return item["label"]

    def get_format_label(self, format_id: str) -> str:
        item = self._format_map.get(format_id)
        if not item:
            raise KeyError(f"Unknown format_id: {format_id}")
        return item["label"]

    def get_unit_price(self, vertical_id: str, format_id: str) -> float:
        if vertical_id not in self._vertical_map:
            raise KeyError(f"Unknown vertical_id: {vertical_id}")
        if format_id not in self._format_map:
            raise KeyError(f"Unknown format_id: {format_id}")
        override = self._overrides.get(vertical_id, {}).get(format_id)
        if override is not None:
            return round(float(override), 2)
        return round(float(self._format_map[format_id]["price"]), 2)

    def calculate_total(self, vertical_id: str, format_id: str, quantity: int) -> float:
        if quantity < 1:
            raise ValueError("Quantity must be at least 1")
        unit_price = self.get_unit_price(vertical_id, format_id)
        return round(unit_price * quantity, 2)

    def format_price(self, amount: float) -> str:
        if float(amount).is_integer():
            return f"{int(amount)}{self.currency_symbol}"
        return f"{amount:.2f}{self.currency_symbol}"
