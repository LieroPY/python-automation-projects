"""Lead intent classification, grounded draft generation, and idempotent SQLite state store."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .pricing_tool import QuoteResult, calculate_quote

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "data" / "assistant.db"
DEFAULT_LEADS_PATH = Path(__file__).resolve().parent / "data" / "sample_leads.json"

logger = logging.getLogger("ai_sales_assistant")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)


@dataclass(frozen=True)
class IntentResult:
    """Structured lead intent classification output."""

    intent: str
    confidence: float
    classifier_mode: str


def _log_event(event: str, **payload: Any) -> None:
    """Emit structured JSON logs for observability."""
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "event": event,
        **payload,
    }
    logger.info(json.dumps(record, ensure_ascii=False))


def classify_intent(message: str) -> IntentResult:
    """Classify customer inquiry into structured categories (booking, pricing, complaint, follow_up, custom_escalation)."""
    text = message.lower()
    if any(kw in text for kw in ("missed", "complaint", "refund", "damaged", "issue", "manager review")):
        return IntentResult(intent="complaint", confidence=0.94, classifier_mode="structured_rules")
    if any(kw in text for kw in ("warehouse", "post-construction", "custom quote", "commercial")):
        return IntentResult(intent="custom_escalation", confidence=0.91, classifier_mode="structured_rules")
    if any(kw in text for kw in ("following up", "follow up", "earlier request", "slots available")):
        return IntentResult(intent="follow_up", confidence=0.90, classifier_mode="structured_rules")
    if any(kw in text for kw in ("book", "moving out", "next tuesday", "friday")):
        return IntentResult(intent="booking", confidence=0.93, classifier_mode="structured_rules")
    if any(kw in text for kw in ("quote", "price", "pricing", "how much", "cost")):
        return IntentResult(intent="pricing", confidence=0.95, classifier_mode="structured_rules")
    return IntentResult(intent="general_inquiry", confidence=0.75, classifier_mode="structured_rules")


def generate_grounded_draft(
    customer_name: str,
    city: str,
    intent: IntentResult,
    quote: QuoteResult,
) -> tuple[str, str]:
    """Generate a personalized email draft strictly grounded in verified pricing output."""
    first_name = customer_name.split()[0] if customer_name.strip() else "there"

    if intent.intent == "complaint":
        subject = f"Follow-up on your service feedback ({city})"
        body = (
            f"Hi {first_name},\n\n"
            "Thank you for letting us know right away. I have flagged your note for our service manager "
            "so we can review what happened and arrange a quick resolution.\n\n"
            "Best regards,\nOperations Team"
        )
        return subject, body

    if quote.requires_manager_review or not quote.verified or quote.total is None:
        subject = f"Your custom request ({city}) — manager review"
        body = (
            f"Hi {first_name},\n\n"
            "Thanks for reaching out! Because your request falls outside our standard package table, "
            "our operations manager is reviewing the details to prepare an accurate tailored quote.\n\n"
            "Best regards,\nSales Team"
        )
        return subject, body

    breakdown_text = "\n".join(f"  - {line}" for line in quote.breakdown)
    subject = f"Your verified quote & availability in {city}"
    body = (
        f"Hi {first_name},\n\n"
        f"Thanks for your message! Here is your exact verified quote for {city}:\n"
        f"{breakdown_text}\n"
        f"Total verified price: {quote.currency} {quote.total:.2f}\n\n"
        "Reply with your preferred date and time window and we will lock in your slot.\n\n"
        "Best regards,\nSales Team"
    )
    return subject, body


class LeadAssistantStore:
    """SQLite-backed lead state machine with strict idempotent send locks."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS leads (
                    lead_id TEXT PRIMARY KEY,
                    customer_name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    city TEXT NOT NULL,
                    service_type TEXT NOT NULL,
                    rooms INTEGER NOT NULL,
                    addons_json TEXT NOT NULL,
                    last_contacted_days_ago INTEGER NOT NULL,
                    message TEXT NOT NULL,
                    intent TEXT NOT NULL,
                    intent_confidence REAL NOT NULL,
                    quote_verified INTEGER NOT NULL,
                    requires_manager_review INTEGER NOT NULL,
                    quote_total REAL,
                    quote_currency TEXT NOT NULL,
                    quote_breakdown_json TEXT NOT NULL,
                    quote_reason TEXT NOT NULL,
                    draft_subject TEXT NOT NULL,
                    draft_body TEXT NOT NULL,
                    status TEXT NOT NULL,
                    sent_message_id TEXT,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def seed_sample_leads(self, leads_path: Path = DEFAULT_LEADS_PATH, reset: bool = False) -> int:
        """Load sample leads, classify intents, compute verified quotes, and store initial drafts."""
        raw_leads: list[dict[str, Any]] = json.loads(leads_path.read_text(encoding="utf-8"))
        with self._connect() as conn:
            if reset:
                conn.execute("DELETE FROM leads")
            existing = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            if existing > 0 and not reset:
                return 0

            now_iso = datetime.now(timezone.utc).isoformat()
            inserted = 0
            for item in raw_leads:
                intent = classify_intent(item["message"])
                quote = calculate_quote(
                    city=item["city"],
                    service_type=item["service_type"],
                    rooms=int(item["rooms"]),
                    addons=item.get("addons", []),
                )
                subject, body = generate_grounded_draft(
                    customer_name=item["customer_name"],
                    city=item["city"],
                    intent=intent,
                    quote=quote,
                )
                initial_status = (
                    "escalated"
                    if (intent.intent == "complaint" or quote.requires_manager_review)
                    else "draft_ready"
                )
                if item["lead_id"] == "LD-1007":
                    initial_status = "sent"
                    sent_id = "msg-preseeded-1007"
                else:
                    sent_id = None

                conn.execute(
                    """
                    INSERT INTO leads (
                        lead_id, customer_name, email, city, service_type, rooms, addons_json,
                        last_contacted_days_ago, message, intent, intent_confidence,
                        quote_verified, requires_manager_review, quote_total, quote_currency,
                        quote_breakdown_json, quote_reason, draft_subject, draft_body,
                        status, sent_message_id, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["lead_id"],
                        item["customer_name"],
                        item["email"],
                        item["city"],
                        item["service_type"],
                        int(item["rooms"]),
                        json.dumps(item.get("addons", [])),
                        int(item["last_contacted_days_ago"]),
                        item["message"],
                        intent.intent,
                        intent.confidence,
                        1 if quote.verified else 0,
                        1 if quote.requires_manager_review else 0,
                        quote.total,
                        quote.currency,
                        json.dumps(quote.breakdown),
                        quote.reason,
                        subject,
                        body,
                        initial_status,
                        sent_id,
                        now_iso,
                    ),
                )
                inserted += 1

            _log_event("leads_seeded", count=inserted, llm_configured=bool(os.getenv("LLM_API_KEY")))
            return inserted

    def list_leads(self) -> list[dict[str, Any]]:
        """Return all leads sorted by lead_id."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM leads ORDER BY lead_id ASC").fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            d = dict(row)
            d["addons"] = json.loads(d.pop("addons_json"))
            d["quote_breakdown"] = json.loads(d.pop("quote_breakdown_json"))
            d["quote_verified"] = bool(d["quote_verified"])
            d["requires_manager_review"] = bool(d["requires_manager_review"])
            results.append(d)
        return results

    def approve_and_send(self, lead_id: str) -> dict[str, Any]:
        """Approve and dispatch email once using an atomic idempotency lock."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
            if row is None:
                raise KeyError(f"Lead not found: {lead_id}")

            if row["status"] == "sent" and row["sent_message_id"]:
                _log_event("idempotent_noop", lead_id=lead_id, sent_message_id=row["sent_message_id"])
                return {
                    "lead_id": lead_id,
                    "status": "sent",
                    "dispatched": False,
                    "idempotent_replay": True,
                    "sent_message_id": row["sent_message_id"],
                }

            message_id = f"msg-{uuid.uuid4().hex[:12]}"
            now_iso = datetime.now(timezone.utc).isoformat()
            cursor = conn.execute(
                """
                UPDATE leads
                SET status = 'sent', sent_message_id = ?, updated_at = ?
                WHERE lead_id = ? AND status != 'sent'
                """,
                (message_id, now_iso, lead_id),
            )
            if cursor.rowcount == 0:
                refreshed = conn.execute("SELECT sent_message_id FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
                return {
                    "lead_id": lead_id,
                    "status": "sent",
                    "dispatched": False,
                    "idempotent_replay": True,
                    "sent_message_id": refreshed["sent_message_id"],
                }

            _log_event("draft_approved_and_sent", lead_id=lead_id, sent_message_id=message_id)
            return {
                "lead_id": lead_id,
                "status": "sent",
                "dispatched": True,
                "idempotent_replay": False,
                "sent_message_id": message_id,
            }

    def reject_lead(self, lead_id: str) -> dict[str, Any]:
        """Mark a draft as rejected by human reviewer."""
        with self._connect() as conn:
            row = conn.execute("SELECT lead_id FROM leads WHERE lead_id = ?", (lead_id,)).fetchone()
            if row is None:
                raise KeyError(f"Lead not found: {lead_id}")
            now_iso = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "UPDATE leads SET status = 'rejected', updated_at = ? WHERE lead_id = ?",
                (now_iso, lead_id),
            )
            _log_event("draft_rejected", lead_id=lead_id)
            return {"lead_id": lead_id, "status": "rejected"}

    def summary_metrics(self) -> dict[str, Any]:
        """Return aggregate dashboard KPIs."""
        leads = self.list_leads()
        return {
            "total_leads": len(leads),
            "quotes_verified": sum(1 for item in leads if item["quote_verified"]),
            "pending_approval": sum(1 for item in leads if item["status"] == "draft_ready"),
            "approved_and_sent": sum(1 for item in leads if item["status"] == "sent"),
            "escalated_to_manager": sum(1 for item in leads if item["status"] == "escalated"),
            "rejected": sum(1 for item in leads if item["status"] == "rejected"),
        }
