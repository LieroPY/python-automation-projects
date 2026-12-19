"""Unit tests for catalog pricing, SQLite persistence, and payment helpers."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from creomedia_bot.config import Catalog
from creomedia_bot.db import BotDatabase
from creomedia_bot.fulfillment import generate_order_creatives, parse_creative_size, resize_image_bytes
from creomedia_bot.payments import request_payment_url

CATALOG_PATH = Path(__file__).resolve().parent / "catalog.json"


def test_catalog_pricing_and_formatting() -> None:
    catalog = Catalog.from_file(CATALOG_PATH)
    assert len(catalog.verticals) == 7
    assert len(catalog.formats) == 4
    assert catalog.get_unit_price("casino", "image") == 5.0
    assert catalog.get_unit_price("casino", "video") == 30.0
    assert catalog.calculate_total("casino", "video", 3) == 90.0
    assert catalog.format_price(90.0) == "90$"
    assert catalog.format_price(12.5) == "12.50$"


def test_catalog_rejects_invalid_quantity_or_id() -> None:
    catalog = Catalog.from_file(CATALOG_PATH)
    with pytest.raises(ValueError):
        catalog.calculate_total("casino", "image", 0)
    with pytest.raises(KeyError):
        catalog.get_unit_price("unknown", "image")


def test_db_order_and_balance_payment_flow(tmp_path: Path) -> None:
    db = BotDatabase(tmp_path / "test.sqlite3")
    user = db.upsert_user(101, "client_one", "Client One")
    assert user["balance"] == 0.0

    order = db.create_order(
        user_id=101,
        vertical_id="casino",
        vertical_label="Онлайн-казино",
        format_id="image",
        format_label="Картинка/Баннер",
        country_language="DE / немецкий",
        traffic_source="Facebook",
        quantity=2,
        creative_size="1080x1080",
        ad_text="Bonus 100%",
        examples=[{"type": "photo", "file_id": "abc123"}],
        comments="Яркий стиль",
        unit_price=5.0,
        total_amount=10.0,
    )
    assert order["status"] == "awaiting_payment"
    assert order["total_amount"] == 10.0
    assert len(order["examples"]) == 1

    # Insufficient balance
    ok, _, bal = db.pay_order_from_balance(order["id"], 101)
    assert not ok
    assert bal == 0.0

    # Credit and pay
    new_bal = db.credit_balance(101, 25.0)
    assert new_bal == 25.0

    ok, paid_order, remaining = db.pay_order_from_balance(order["id"], 101)
    assert ok
    assert paid_order is not None
    assert paid_order["status"] == "paid"
    assert paid_order["payment_method"] == "balance"
    assert remaining == 15.0

    # Idempotent repeat payment check
    ok_again, _, remaining_again = db.pay_order_from_balance(order["id"], 101)
    assert ok_again
    assert remaining_again == 15.0


def test_request_payment_url_returns_none_without_webhook() -> None:
    result = asyncio.run(request_payment_url(None, {"order_id": 1, "amount": 10}))
    assert result is None


def test_parse_creative_size_and_auto_fulfillment(tmp_path: Path) -> None:
    assert parse_creative_size("1080x1920") == (1080, 1920)
    assert parse_creative_size("1200х628") == (1200, 628)
    assert parse_creative_size("9:16") == (1080, 1920)
    assert parse_creative_size("unknown") == (1080, 1080)

    banner_order = {
        "id": 7,
        "format_id": "image",
        "vertical_id": "casino",
        "vertical_label": "Онлайн-казино",
        "ad_text": "Бонус 100% на первый депозит",
        "country_language": "DE / немецкий",
        "creative_size": "1080x1080",
        "quantity": 2,
    }
    banner_paths = asyncio.run(generate_order_creatives(banner_order, tmp_path / "gen"))
    assert len(banner_paths) == 2
    assert all(p.exists() and p.stat().st_size > 1000 for p in banner_paths)

    src_bytes = banner_paths[0].read_bytes()
    resized = resize_image_bytes(src_bytes, (1200, 628))
    assert len(resized) > 1000
