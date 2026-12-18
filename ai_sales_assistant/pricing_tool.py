"""Deterministic rule-based pricing engine to prevent LLM quote hallucinations."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_RULES_PATH = Path(__file__).resolve().parent / "data" / "pricing_rules.json"


@dataclass(frozen=True)
class QuoteResult:
    """Verified quote breakdown or manager-escalation flag."""

    verified: bool
    requires_manager_review: bool
    currency: str
    subtotal: float | None
    city_multiplier: float | None
    total: float | None
    breakdown: list[str] = field(default_factory=list)
    reason: str = ""


def load_pricing_rules(rules_path: Path = DEFAULT_RULES_PATH) -> dict[str, Any]:
    """Load canonical pricing rules from JSON."""
    return json.loads(rules_path.read_text(encoding="utf-8"))


def calculate_quote(
    city: str,
    service_type: str,
    rooms: int,
    addons: list[str] | None = None,
    rules_path: Path = DEFAULT_RULES_PATH,
) -> QuoteResult:
    """Compute an exact quote strictly from pricing rules; escalate out-of-scope requests."""
    rules = load_pricing_rules(rules_path)
    currency = rules.get("currency", "USD")
    cities: dict[str, float] = rules.get("cities", {})
    services: dict[str, dict[str, Any]] = rules.get("services", {})
    addon_catalog: dict[str, dict[str, Any]] = rules.get("addons", {})

    if city not in cities:
        return QuoteResult(
            verified=False,
            requires_manager_review=True,
            currency=currency,
            subtotal=None,
            city_multiplier=None,
            total=None,
            reason=f"Unsupported service city '{city}'; requires manual manager quote.",
        )

    if service_type not in services:
        return QuoteResult(
            verified=False,
            requires_manager_review=True,
            currency=currency,
            subtotal=None,
            city_multiplier=None,
            total=None,
            reason=f"Custom or unlisted service '{service_type}'; requires manual manager quote.",
        )

    svc = services[service_type]
    max_rooms = int(svc.get("max_rooms", 8))
    if rooms < 1 or rooms > max_rooms:
        return QuoteResult(
            verified=False,
            requires_manager_review=True,
            currency=currency,
            subtotal=None,
            city_multiplier=None,
            total=None,
            reason=f"Room count ({rooms}) outside standard range 1..{max_rooms}; escalate to manager.",
        )

    base_price = float(svc["base_price"])
    per_room = float(svc["per_room"])
    room_charge = round(rooms * per_room, 2)
    breakdown = [
        f"{svc['label']} base: {currency} {base_price:.2f}",
        f"Rooms ({rooms} x {currency} {per_room:.2f}): {currency} {room_charge:.2f}",
    ]

    addon_total = 0.0
    for addon_key in addons or []:
        if addon_key not in addon_catalog:
            return QuoteResult(
                verified=False,
                requires_manager_review=True,
                currency=currency,
                subtotal=None,
                city_multiplier=None,
                total=None,
                reason=f"Unknown add-on '{addon_key}'; requires manager confirmation.",
            )
        addon_info = addon_catalog[addon_key]
        addon_price = float(addon_info["price"])
        addon_total += addon_price
        breakdown.append(f"Add-on ({addon_info['label']}): {currency} {addon_price:.2f}")

    subtotal = round(base_price + room_charge + addon_total, 2)
    multiplier = float(cities[city])
    total = round(subtotal * multiplier, 2)
    if multiplier != 1.0:
        breakdown.append(f"{city} location factor (x{multiplier:.2f}): {currency} {total:.2f}")

    return QuoteResult(
        verified=True,
        requires_manager_review=False,
        currency=currency,
        subtotal=subtotal,
        city_multiplier=multiplier,
        total=total,
        breakdown=breakdown,
        reason="Verified against official pricing table.",
    )
