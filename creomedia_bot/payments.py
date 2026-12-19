"""Payment link creation helpers (Make.com webhook or balance payment)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


async def request_payment_url(
    webhook_url: str | None,
    payload: dict[str, Any],
    timeout_seconds: float = 15.0,
) -> str | None:
    """POST order/top-up payload to an external webhook (e.g. Make.com) and return payment_url."""
    if not webhook_url:
        return None
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.post(webhook_url, json=payload)
            response.raise_for_status()
            data = response.json()
    except Exception as exc:
        logger.warning("Payment webhook failed (%s): %s", webhook_url, exc)
        return None

    if isinstance(data, dict):
        url = data.get("payment_url") or data.get("url") or data.get("invoice_url")
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            return url
    return None
