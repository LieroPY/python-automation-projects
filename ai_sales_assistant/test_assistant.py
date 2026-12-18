"""Unit and API tests for ai_sales_assistant."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from ai_sales_assistant.app import create_app
from ai_sales_assistant.assistant import LeadAssistantStore, classify_intent
from ai_sales_assistant.pricing_tool import calculate_quote


def test_deterministic_pricing_and_escalation() -> None:
    """Verify exact quote math and manager escalation for unknown cities/services."""
    quote = calculate_quote(
        city="London",
        service_type="deep_clean",
        rooms=3,
        addons=["oven_clean"],
    )
    # (120 + 3*30 + 35) * 1.15 = 245 * 1.15 = 281.75
    assert quote.verified is True
    assert quote.requires_manager_review is False
    assert quote.total == 281.75

    escalated = calculate_quote(
        city="Birmingham",
        service_type="post_construction_warehouse",
        rooms=12,
        addons=[],
    )
    assert escalated.verified is False
    assert escalated.requires_manager_review is True
    assert escalated.total is None


def test_intent_classification() -> None:
    """Verify structured intent routing across common lead categories."""
    assert classify_intent("We are moving out and need to book end of tenancy").intent == "booking"
    assert classify_intent("How much would a 3-room clean cost?").intent == "pricing"
    assert classify_intent("Yesterday's cleaner missed the hallway").intent == "complaint"


def test_idempotent_approval_lock(tmp_path: Path) -> None:
    """Calling approve_and_send twice must only dispatch once and replay safely."""
    store = LeadAssistantStore(db_path=tmp_path / "test_assistant.db")
    store.seed_sample_leads(reset=True)

    first = store.approve_and_send("LD-1001")
    assert first["dispatched"] is True
    assert first["idempotent_replay"] is False
    assert first["status"] == "sent"

    second = store.approve_and_send("LD-1001")
    assert second["dispatched"] is False
    assert second["idempotent_replay"] is True
    assert second["sent_message_id"] == first["sent_message_id"]


def test_fastapi_endpoints_and_dashboard(tmp_path: Path) -> None:
    """Verify /health, /api/leads, approval endpoint, and HTML dashboard."""
    test_app = create_app(db_path=tmp_path / "api_assistant.db")
    client = TestClient(test_app)

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"

    leads_resp = client.get("/api/leads")
    assert leads_resp.status_code == 200
    payload = leads_resp.json()
    assert payload["metrics"]["total_leads"] == 8

    approve_resp = client.post("/api/leads/LD-1002/approve")
    assert approve_resp.status_code == 200
    assert approve_resp.json()["dispatched"] is True

    dash_resp = client.get("/")
    assert dash_resp.status_code == 200
    assert "AI Sales Outreach" in dash_resp.text
    assert "Hannah Bennett" in dash_resp.text
