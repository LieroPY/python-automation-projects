"""FastAPI PDF invoice analytics dashboard and upload API."""

from __future__ import annotations

import html
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse

from .extractor import (
    InvoiceRecord,
    parse_invoice_pdf,
    process_invoice_directory,
    summarize_invoices,
)

DEFAULT_SAMPLE_DIR = Path(__file__).resolve().parent / "sample_pdfs"


def create_app(sample_dir: Path = DEFAULT_SAMPLE_DIR) -> FastAPI:
    """Build FastAPI app serving parsed PDF invoice analytics and upload validation."""
    application = FastAPI(title="PDF Invoice Extractor & Validator API", version="1.0.0")

    @application.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "service": "invoice_pdf_extractor"}

    @application.get("/api/invoices")
    def list_invoices() -> dict[str, object]:
        records = process_invoice_directory(sample_dir) if sample_dir.exists() else []
        return {
            "summary": summarize_invoices(records),
            "invoices": [r.__dict__ for r in records],
        }

    @application.post("/api/upload")
    async def upload_invoice(file: UploadFile = File(...)) -> dict[str, object]:
        if not (file.filename or "").lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="Only PDF files are supported.")
        content = await file.read()
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(content)
            tmp_path = Path(tmp.name)
        try:
            rec = parse_invoice_pdf(tmp_path)
            existing = process_invoice_directory(sample_dir) if sample_dir.exists() else []
            if any(e.invoice_number.upper() == rec.invoice_number.upper() for e in existing):
                status = "DUPLICATE"
                notes = f"Matches existing invoice {rec.invoice_number}"
            else:
                status = rec.status
                notes = rec.notes
            return {
                "file_name": file.filename,
                "invoice_number": rec.invoice_number,
                "vendor": rec.vendor,
                "subtotal": rec.subtotal,
                "tax": rec.tax,
                "total": rec.total,
                "expected_total": rec.expected_total,
                "status": status,
                "notes": notes,
            }
        finally:
            tmp_path.unlink(missing_ok=True)

    @application.get("/", response_class=HTMLResponse)
    def dashboard() -> str:
        records = process_invoice_directory(sample_dir) if sample_dir.exists() else []
        summary = summarize_invoices(records)
        return _render_dashboard_html(summary, records)

    return application


def _render_dashboard_html(summary: dict[str, object], records: list[InvoiceRecord]) -> str:
    rows_html: list[str] = []
    for r in records:
        st_cls = {
            "VERIFIED": "st-ok",
            "DUPLICATE": "st-dup",
            "MATH_MISMATCH": "st-err",
        }.get(r.status, "st-dup")
        rows_html.append(
            "<tr>"
            f'<td class="mono">{html.escape(r.invoice_number)}</td>'
            f'<td><div class="vendor">{html.escape(r.vendor)}</div>'
            f'<div class="fname">{html.escape(r.file_name)}</div></td>'
            f'<td>{html.escape(r.issue_date)}</td>'
            f'<td>{html.escape(r.due_date)}</td>'
            f'<td class="num">${r.subtotal:,.2f}</td>'
            f'<td class="num">${r.tax:,.2f}</td>'
            f'<td class="num bold">${r.total:,.2f}</td>'
            f'<td class="num">${r.expected_total:,.2f}</td>'
            f'<td><span class="badge {st_cls}">{html.escape(r.status)}</span></td>'
            f'<td class="notes">{html.escape(r.notes)}</td>'
            "</tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>PDF Invoice Extractor &amp; Validation Ledger</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, sans-serif;
    background: #f4f6f9;
    color: #1e293b;
    padding: 24px 28px;
  }}
  .container {{ max-width: 1540px; margin: 0 auto; }}
  .header {{
    display: flex; align-items: center; justify-content: space-between;
    margin-bottom: 20px; padding-bottom: 16px; border-bottom: 1px solid #dbe2ea;
  }}
  .header h1 {{ font-size: 22px; font-weight: 700; color: #0f172a; }}
  .header p {{ font-size: 13px; color: #475569; margin-top: 4px; }}
  .pills {{ display: flex; gap: 10px; }}
  .pill {{
    background: #ffffff; border: 1px solid #cbd5e1; color: #334155;
    padding: 6px 12px; border-radius: 6px; font-size: 12px; font-weight: 600;
  }}
  .pill.accent {{ background: #eff6ff; border-color: #93c5fd; color: #1d4ed8; }}
  .kpis {{
    display: grid; grid-template-columns: repeat(5, 1fr); gap: 14px; margin-bottom: 20px;
  }}
  .kpi {{
    background: #ffffff; border: 1px solid #dbe2ea; border-radius: 10px; padding: 14px 16px;
    box-shadow: 0 1px 2px rgba(15,23,42,0.04);
  }}
  .kpi-label {{ font-size: 11.5px; color: #64748b; font-weight: 700; text-transform: uppercase; letter-spacing: 0.4px; }}
  .kpi-val {{ font-size: 25px; font-weight: 700; color: #0f172a; margin-top: 6px; }}
  .kpi-val.ok {{ color: #047857; }}
  .kpi-val.warn {{ color: #b45309; }}
  .kpi-val.err {{ color: #be123c; }}
  .kpi-val.blue {{ color: #1d4ed8; }}
  .panel {{
    background: #ffffff; border: 1px solid #dbe2ea; border-radius: 12px; overflow: hidden;
    box-shadow: 0 1px 3px rgba(15,23,42,0.05);
  }}
  .panel-hdr {{
    padding: 14px 18px; background: #f8fafc; border-bottom: 1px solid #dbe2ea;
    display: flex; align-items: center; justify-content: space-between;
  }}
  .panel-hdr h2 {{ font-size: 14.5px; font-weight: 700; color: #0f172a; }}
  .panel-hdr span {{ font-size: 12px; color: #64748b; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th {{
    text-align: left; padding: 11px 14px; background: #1f4e78; color: #ffffff;
    font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.4px;
  }}
  th.num {{ text-align: right; }}
  td {{ padding: 11px 14px; border-bottom: 1px solid #e2e8f0; vertical-align: middle; }}
  tr:nth-child(even) td {{ background: #fafbfd; }}
  tr:last-child td {{ border-bottom: none; }}
  .mono {{ font-family: "Cascadia Code", Consolas, monospace; font-weight: 600; color: #1e40af; white-space: nowrap; }}
  .vendor {{ font-weight: 600; color: #0f172a; }}
  .fname {{ font-size: 11.5px; color: #64748b; margin-top: 2px; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  .bold {{ font-weight: 700; color: #0f172a; }}
  .badge {{ display: inline-block; padding: 3px 10px; border-radius: 12px; font-size: 11.5px; font-weight: 700; white-space: nowrap; }}
  .st-ok {{ background: #d1fae5; color: #065f46; }}
  .st-dup {{ background: #fef3c7; color: #92400e; }}
  .st-err {{ background: #ffe4e6; color: #9f1239; }}
  .notes {{ font-size: 12px; color: #475569; }}
</style>
</head>
<body>
<div class="container">
  <div class="header">
    <div>
      <h1>PDF Invoice Extractor &amp; Validation Ledger</h1>
      <p>Automated pypdf Extraction &middot; Subtotal + Tax Math Verification &middot; Duplicate Detection &middot; 3-Sheet Excel Export</p>
    </div>
    <div class="pills">
      <div class="pill accent">POST /api/upload (PDF)</div>
      <div class="pill">invoice_ledger.xlsx</div>
      <div class="pill">CSV &amp; JSON Export</div>
    </div>
  </div>

  <div class="kpis">
    <div class="kpi"><div class="kpi-label">PDFs Parsed</div><div class="kpi-val">{summary["total_invoices"]}</div></div>
    <div class="kpi"><div class="kpi-label">Math Verified</div><div class="kpi-val ok">{summary["verified_count"]}</div></div>
    <div class="kpi"><div class="kpi-label">Duplicates Flagged</div><div class="kpi-val warn">{summary["duplicate_count"]}</div></div>
    <div class="kpi"><div class="kpi-label">Math Mismatches</div><div class="kpi-val err">{summary["math_mismatch_count"]}</div></div>
    <div class="kpi"><div class="kpi-label">Verified Value</div><div class="kpi-val blue">${float(summary["total_verified_value"]):,.2f}</div></div>
  </div>

  <div class="panel">
    <div class="panel-hdr">
      <h2>Extracted Invoice Ledger</h2>
      <span>Cross-checked automatically against Subtotal + Tax = Total and prior invoice numbers</span>
    </div>
    <table>
      <thead>
        <tr>
          <th>Invoice #</th>
          <th>Vendor &amp; Source PDF</th>
          <th>Issue Date</th>
          <th>Due Date</th>
          <th class="num">Subtotal</th>
          <th class="num">Tax</th>
          <th class="num">Total</th>
          <th class="num">Expected</th>
          <th>Status</th>
          <th>Validation Notes</th>
        </tr>
      </thead>
      <tbody>
        {"".join(rows_html)}
      </tbody>
    </table>
  </div>
</div>
</body>
</html>
"""


app = create_app()
