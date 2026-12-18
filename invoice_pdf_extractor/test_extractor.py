"""Unit and API tests for invoice_pdf_extractor."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from invoice_pdf_extractor.app import create_app
from invoice_pdf_extractor.extractor import export_ledger, process_invoice_directory, summarize_invoices
from invoice_pdf_extractor.generate_sample_invoices import generate_sample_invoices


def test_pdf_extraction_validation_and_excel(tmp_path: Path) -> None:
    """Generate sample PDFs, verify extraction/duplicate/math checks, and test 3-sheet Excel export."""
    pdf_dir = tmp_path / "pdfs"
    out_dir = tmp_path / "reports"
    generate_sample_invoices(pdf_dir)

    records = process_invoice_directory(pdf_dir)
    assert len(records) == 8

    summary = summarize_invoices(records)
    assert summary["verified_count"] == 6
    assert summary["duplicate_count"] == 1
    assert summary["math_mismatch_count"] == 1

    xlsx_path, csv_path, json_path = export_ledger(records, out_dir)
    assert xlsx_path.exists()
    assert csv_path.exists()
    assert json_path.exists()

    wb = load_workbook(xlsx_path)
    assert wb.sheetnames == ["Summary KPIs", "All Invoices", "Anomalies & Duplicates"]
    assert wb["All Invoices"].max_row == 9
    assert wb["Anomalies & Duplicates"].max_row == 3


def test_invoice_fastapi_endpoints_and_upload(tmp_path: Path) -> None:
    """Verify FastAPI /api/invoices, live PDF /api/upload, and HTML dashboard."""
    pdf_dir = tmp_path / "pdfs"
    created = generate_sample_invoices(pdf_dir)
    client = TestClient(create_app(sample_dir=pdf_dir))

    resp = client.get("/api/invoices")
    assert resp.status_code == 200
    assert resp.json()["summary"]["total_invoices"] == 8

    with created[0].open("rb") as fh:
        up_resp = client.post(
            "/api/upload",
            files={"file": (created[0].name, fh, "application/pdf")},
        )
    assert up_resp.status_code == 200
    assert up_resp.json()["status"] == "DUPLICATE"

    dash_resp = client.get("/")
    assert dash_resp.status_code == 200
    assert "PDF Invoice Extractor" in dash_resp.text
    assert "Nordic Cloud Hosting AS" in dash_resp.text
