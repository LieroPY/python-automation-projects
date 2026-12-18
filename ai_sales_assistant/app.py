"""FastAPI approval dashboard and API for the AI sales outreach assistant."""

from __future__ import annotations

import html
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from .assistant import DEFAULT_DB_PATH, LeadAssistantStore


def create_app(db_path: Path = DEFAULT_DB_PATH) -> FastAPI:
    """Build and configure the FastAPI application with seeded demo leads."""
    application = FastAPI(title="AI Sales Outreach & Pricing Guardrail API", version="1.0.0")
    store = LeadAssistantStore(db_path=db_path)
    store.seed_sample_leads()

    @application.get("/health")
    def health() -> dict[str, object]:
        metrics = store.summary_metrics()
        return {"status": "ok", "service": "ai_sales_assistant", "metrics": metrics}

    @application.get("/api/leads")
    def get_leads() -> dict[str, object]:
        return {"metrics": store.summary_metrics(), "leads": store.list_leads()}

    @application.post("/api/leads/{lead_id}/approve")
    def approve_lead(lead_id: str) -> dict[str, object]:
        try:
            return store.approve_and_send(lead_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.post("/api/leads/{lead_id}/reject")
    def reject_lead(lead_id: str) -> dict[str, object]:
        try:
            return store.reject_lead(lead_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.get("/", response_class=HTMLResponse)
    def dashboard() -> str:
        metrics = store.summary_metrics()
        leads = store.list_leads()
        return _render_dashboard_html(metrics, leads)

    return application


def _render_dashboard_html(metrics: dict[str, object], leads: list[dict[str, object]]) -> str:
    """Render a self-contained HTML approval dashboard."""
    rows_html: list[str] = []
    for item in leads:
        intent = str(item["intent"])
        status = str(item["status"])
        verified = bool(item["quote_verified"])
        quote_total = item["quote_total"]
        currency = str(item["quote_currency"])
        quote_str = f"{currency} {float(quote_total):.2f}" if quote_total is not None else "Manual Quote"
        breakdown = item.get("quote_breakdown") or []
        breakdown_hint = " | ".join(str(x) for x in breakdown[:2]) if breakdown else str(item["quote_reason"])
        draft_preview = str(item["draft_body"]).splitlines()[2] if len(str(item["draft_body"]).splitlines()) > 2 else str(item["draft_subject"])

        status_cls = f"st-{status}"
        status_label = {
            "draft_ready": "Pending Approval",
            "sent": "Approved & Sent",
            "escalated": "Escalated",
            "rejected": "Rejected",
        }.get(status, status)

        badge_cls = "q-ok" if verified else "q-warn"
        badge_txt = f"VERIFIED ({quote_str})" if verified else "ESCALATE"

        if status == "draft_ready":
            actions = (
                f'<button class="btn btn-ok" onclick="act(\'{item["lead_id"]}\',\'approve\')">Approve &amp; Send</button>'
                f'<button class="btn btn-no" onclick="act(\'{item["lead_id"]}\',\'reject\')">Skip</button>'
            )
        elif status == "sent":
            actions = f'<span class="msg-id">{html.escape(str(item.get("sent_message_id") or ""))}</span>'
        else:
            actions = '<span class="msg-id">Manager Queue</span>'

        rows_html.append(
            "<tr>"
            f'<td class="mono">{html.escape(str(item["lead_id"]))}</td>'
            f'<td><div class="cust-name">{html.escape(str(item["customer_name"]))}</div>'
            f'<div class="cust-sub">{html.escape(str(item["city"]))} &middot; {html.escape(str(item["email"]))}</div></td>'
            f'<td><span class="intent-pill in-{html.escape(intent)}">{html.escape(intent)}</span></td>'
            f'<td><div><span class="quote-pill {badge_cls}">{html.escape(badge_txt)}</span></div>'
            f'<div class="quote-sub">{html.escape(breakdown_hint)}</div></td>'
            f'<td class="draft-cell"><div class="draft-subj">{html.escape(str(item["draft_subject"]))}</div>'
            f'<div class="draft-prev">{html.escape(draft_preview)}</div></td>'
            f'<td><span class="st-pill {status_cls}">{html.escape(status_label)}</span></td>'
            f'<td class="act-cell">{actions}</td>'
            "</tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>AI Sales Assistant — Pricing Guardrail &amp; Approval Queue</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, sans-serif;
    background: #0f172a;
    color: #e2e8f0;
    padding: 24px 28px;
  }}
  .container {{ max-width: 1540px; margin: 0 auto; }}
  .header {{
    display: flex; align-items: center; justify-content: space-between;
    margin-bottom: 20px; padding-bottom: 16px; border-bottom: 1px solid #1e293b;
  }}
  .title-wrap h1 {{ font-size: 22px; font-weight: 700; color: #f8fafc; letter-spacing: -0.2px; }}
  .title-wrap p {{ font-size: 13px; color: #94a3b8; margin-top: 4px; }}
  .api-pills {{ display: flex; gap: 10px; }}
  .api-pill {{
    background: #1e293b; border: 1px solid #334155; color: #cbd5e1;
    padding: 6px 12px; border-radius: 6px; font-size: 12px; font-weight: 600;
  }}
  .api-pill.live {{ border-color: #10b981; color: #34d399; background: rgba(16,185,129,0.1); }}
  .kpis {{
    display: grid; grid-template-columns: repeat(5, 1fr); gap: 14px; margin-bottom: 20px;
  }}
  .kpi {{
    background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 14px 16px;
  }}
  .kpi-label {{ font-size: 12px; color: #94a3b8; font-weight: 600; text-transform: uppercase; letter-spacing: 0.4px; }}
  .kpi-num {{ font-size: 26px; font-weight: 700; color: #f8fafc; margin-top: 6px; }}
  .kpi-num.green {{ color: #34d399; }}
  .kpi-num.amber {{ color: #fbbf24; }}
  .kpi-num.blue {{ color: #60a5fa; }}
  .kpi-num.rose {{ color: #fb7185; }}
  .panel {{
    background: #1e293b; border: 1px solid #334155; border-radius: 12px; overflow: hidden;
  }}
  .panel-hdr {{
    padding: 14px 18px; background: #162033; border-bottom: 1px solid #334155;
    display: flex; align-items: center; justify-content: space-between;
  }}
  .panel-hdr h2 {{ font-size: 14.5px; font-weight: 600; color: #f1f5f9; }}
  .panel-hdr span {{ font-size: 12px; color: #94a3b8; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th {{
    text-align: left; padding: 11px 14px; background: #0f172a; color: #94a3b8;
    font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.4px; border-bottom: 1px solid #334155;
  }}
  td {{ padding: 12px 14px; border-bottom: 1px solid #283548; vertical-align: middle; }}
  tr:last-child td {{ border-bottom: none; }}
  .mono {{ font-family: "Cascadia Code", Consolas, monospace; color: #93c5fd; font-weight: 600; white-space: nowrap; }}
  .cust-name {{ font-weight: 600; color: #f8fafc; }}
  .cust-sub {{ font-size: 12px; color: #94a3b8; margin-top: 2px; }}
  .intent-pill {{
    display: inline-block; padding: 3px 9px; border-radius: 12px; font-size: 11.5px; font-weight: 600;
    background: #334155; color: #e2e8f0;
  }}
  .in-booking {{ background: rgba(59,130,246,0.18); color: #93c5fd; }}
  .in-pricing {{ background: rgba(16,185,129,0.18); color: #6ee7b7; }}
  .in-follow_up {{ background: rgba(168,85,247,0.18); color: #d8b4fe; }}
  .in-complaint, .in-custom_escalation {{ background: rgba(244,63,94,0.18); color: #fda4af; }}
  .quote-pill {{
    display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 11.5px; font-weight: 700;
  }}
  .q-ok {{ background: rgba(16,185,129,0.15); color: #34d399; border: 1px solid rgba(16,185,129,0.35); }}
  .q-warn {{ background: rgba(245,158,11,0.15); color: #fbbf24; border: 1px solid rgba(245,158,11,0.35); }}
  .quote-sub {{ font-size: 11.5px; color: #94a3b8; margin-top: 4px; max-width: 280px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .draft-cell {{ max-width: 320px; }}
  .draft-subj {{ font-weight: 600; color: #e2e8f0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .draft-prev {{ font-size: 12px; color: #94a3b8; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .st-pill {{ display: inline-block; padding: 4px 10px; border-radius: 14px; font-size: 11.5px; font-weight: 600; white-space: nowrap; }}
  .st-draft_ready {{ background: rgba(245,158,11,0.18); color: #fcd34d; }}
  .st-sent {{ background: rgba(16,185,129,0.18); color: #34d399; }}
  .st-escalated {{ background: rgba(244,63,94,0.18); color: #fda4af; }}
  .st-rejected {{ background: #334155; color: #94a3b8; }}
  .act-cell {{ white-space: nowrap; }}
  .btn {{
    border: none; border-radius: 6px; padding: 6px 11px; font-size: 12px; font-weight: 600; cursor: pointer;
    margin-right: 6px;
  }}
  .btn-ok {{ background: #10b981; color: #052e16; }}
  .btn-no {{ background: #334155; color: #e2e8f0; }}
  .msg-id {{ font-family: "Cascadia Code", Consolas, monospace; font-size: 11.5px; color: #94a3b8; }}
</style>
</head>
<body>
<div class="container">
  <div class="header">
    <div class="title-wrap">
      <h1>AI Sales Outreach &amp; Deterministic Pricing Assistant</h1>
      <p>Rule-Book Verified Quotes &middot; Intent Routing &middot; Human-in-the-Loop Approval &amp; Idempotent Dispatch</p>
    </div>
    <div class="api-pills">
      <div class="api-pill live">GET /health &bull; OK</div>
      <div class="api-pill">SQLite Lock Guard</div>
      <div class="api-pill">Zero-Hallucination Pricing</div>
    </div>
  </div>

  <div class="kpis">
    <div class="kpi"><div class="kpi-label">Total Leads</div><div class="kpi-num">{metrics["total_leads"]}</div></div>
    <div class="kpi"><div class="kpi-label">Rule-Verified Quotes</div><div class="kpi-num green">{metrics["quotes_verified"]}</div></div>
    <div class="kpi"><div class="kpi-label">Pending Approval</div><div class="kpi-num amber">{metrics["pending_approval"]}</div></div>
    <div class="kpi"><div class="kpi-label">Approved &amp; Sent</div><div class="kpi-num blue">{metrics["approved_and_sent"]}</div></div>
    <div class="kpi"><div class="kpi-label">Manager Escalations</div><div class="kpi-num rose">{metrics["escalated_to_manager"]}</div></div>
  </div>

  <div class="panel">
    <div class="panel-hdr">
      <h2>Lead Queue &amp; Verified Drafts</h2>
      <span>All quotes computed deterministically from pricing_rules.json before draft generation</span>
    </div>
    <table>
      <thead>
        <tr>
          <th>Lead ID</th>
          <th>Customer</th>
          <th>Intent</th>
          <th>Deterministic Quote</th>
          <th>Email Draft Preview</th>
          <th>Status</th>
          <th>Action</th>
        </tr>
      </thead>
      <tbody>
        {"".join(rows_html)}
      </tbody>
    </table>
  </div>
</div>
<script>
async function act(leadId, action) {{
  await fetch(`/api/leads/${{leadId}}/${{action}}`, {{ method: 'POST' }});
  window.location.reload();
}}
</script>
</body>
</html>
"""


app = create_app()
