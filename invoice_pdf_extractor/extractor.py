"""Extract structured fields from PDF invoices, validate math/duplicates, and export Excel/CSV/JSON."""

from __future__ import annotations

import argparse
import csv
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pypdf import PdfReader

_HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_HEADER_FONT = Font(color="FFFFFF", bold=True)


@dataclass(frozen=True)
class InvoiceRecord:
    """Extracted and validated invoice record."""

    file_name: str
    invoice_number: str
    vendor: str
    issue_date: str
    due_date: str
    currency: str
    subtotal: float
    tax: float
    total: float
    expected_total: float
    status: str
    notes: str


def _extract_field(text: str, label: str, default: str = "") -> str:
    match = re.search(rf"\b{re.escape(label)}:\s*(.+)", text, re.IGNORECASE)
    return match.group(1).strip() if match else default


def _extract_amount(text: str, label: str) -> float:
    match = re.search(rf"\b{re.escape(label)}:\s*\$?([0-9]+(?:,[0-9]{{3}})*(?:\.[0-9]{{2}})?)", text, re.IGNORECASE)
    if not match:
        raise ValueError(f"Missing numeric field '{label}' in PDF text.")
    return round(float(match.group(1).replace(",", "")), 2)


def parse_invoice_pdf(pdf_path: Path) -> InvoiceRecord:
    """Extract invoice fields and verify arithmetic from a single PDF file."""
    reader = PdfReader(str(pdf_path))
    full_text = "\n".join((page.extract_text() or "") for page in reader.pages)

    invoice_number = _extract_field(full_text, "Invoice Number", default=pdf_path.stem)
    vendor = _extract_field(full_text, "Vendor", default="Unknown Vendor")
    issue_date = _extract_field(full_text, "Issue Date", default="-")
    due_date = _extract_field(full_text, "Due Date", default="-")
    currency = _extract_field(full_text, "Currency", default="USD")

    subtotal = _extract_amount(full_text, "Subtotal")
    tax = _extract_amount(full_text, "Tax")
    total = _extract_amount(full_text, "Total")
    expected_total = round(subtotal + tax, 2)

    if abs(expected_total - total) > 0.01:
        status = "MATH_MISMATCH"
        notes = f"Expected {expected_total:.2f} (subtotal + tax), PDF shows {total:.2f}"
    else:
        status = "VERIFIED"
        notes = "Arithmetic verified"

    return InvoiceRecord(
        file_name=pdf_path.name,
        invoice_number=invoice_number,
        vendor=vendor,
        issue_date=issue_date,
        due_date=due_date,
        currency=currency,
        subtotal=subtotal,
        tax=tax,
        total=total,
        expected_total=expected_total,
        status=status,
        notes=notes,
    )


def process_invoice_directory(input_dir: Path) -> list[InvoiceRecord]:
    """Parse all PDFs in input_dir and flag cross-batch duplicate invoice numbers."""
    if not input_dir.exists() or not input_dir.is_dir():
        raise FileNotFoundError(f"Invoice folder not found: {input_dir}")

    pdf_files = sorted(input_dir.glob("*.pdf"))
    seen_invoices: dict[str, str] = {}
    records: list[InvoiceRecord] = []

    for pdf_path in pdf_files:
        rec = parse_invoice_pdf(pdf_path)
        key = rec.invoice_number.strip().upper()
        if key in seen_invoices:
            rec = InvoiceRecord(
                file_name=rec.file_name,
                invoice_number=rec.invoice_number,
                vendor=rec.vendor,
                issue_date=rec.issue_date,
                due_date=rec.due_date,
                currency=rec.currency,
                subtotal=rec.subtotal,
                tax=rec.tax,
                total=rec.total,
                expected_total=rec.expected_total,
                status="DUPLICATE",
                notes=f"Duplicate of {seen_invoices[key]}",
            )
        else:
            seen_invoices[key] = rec.file_name
        records.append(rec)

    return records


def summarize_invoices(records: list[InvoiceRecord]) -> dict[str, object]:
    """Compute aggregate ledger KPIs."""
    verified_records = [r for r in records if r.status == "VERIFIED"]
    anomalies = [r for r in records if r.status != "VERIFIED"]
    total_verified_value = round(sum(r.total for r in verified_records), 2)
    return {
        "total_invoices": len(records),
        "verified_count": len(verified_records),
        "anomaly_count": len(anomalies),
        "duplicate_count": sum(1 for r in records if r.status == "DUPLICATE"),
        "math_mismatch_count": sum(1 for r in records if r.status == "MATH_MISMATCH"),
        "total_verified_value": total_verified_value,
    }


def _style_header(ws, headers: Iterable[str]) -> None:
    hdrs = list(headers)
    ws.append(hdrs)
    for col_idx in range(1, len(hdrs) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.freeze_panes = "A2"


def _autofit(ws, max_width: int = 48) -> None:
    for col_cells in ws.columns:
        col_letter = get_column_letter(col_cells[0].column)
        longest = max(len(str(c.value or "")) for c in col_cells)
        ws.column_dimensions[col_letter].width = min(max(longest + 3, 12), max_width)


def export_ledger(records: list[InvoiceRecord], output_dir: Path) -> tuple[Path, Path, Path]:
    """Export parsed invoices to styled 3-sheet Excel, CSV, and JSON files."""
    output_dir.mkdir(parents=True, exist_ok=True)
    xlsx_path = output_dir / "invoice_ledger.xlsx"
    csv_path = output_dir / "invoice_ledger.csv"
    json_path = output_dir / "invoice_ledger.json"

    headers = [
        "File Name",
        "Invoice #",
        "Vendor",
        "Issue Date",
        "Due Date",
        "Currency",
        "Subtotal",
        "Tax",
        "Total",
        "Expected Total",
        "Status",
        "Notes",
    ]

    with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        for r in records:
            writer.writerow(
                [
                    r.file_name,
                    r.invoice_number,
                    r.vendor,
                    r.issue_date,
                    r.due_date,
                    r.currency,
                    f"{r.subtotal:.2f}",
                    f"{r.tax:.2f}",
                    f"{r.total:.2f}",
                    f"{r.expected_total:.2f}",
                    r.status,
                    r.notes,
                ]
            )

    summary = summarize_invoices(records)
    json_path.write_text(
        json.dumps({"summary": summary, "invoices": [asdict(r) for r in records]}, indent=2),
        encoding="utf-8",
    )

    wb = Workbook()
    ws_sum = wb.active
    ws_sum.title = "Summary KPIs"
    _style_header(ws_sum, ["Metric", "Value"])
    for label, val in [
        ("Total PDFs Processed", summary["total_invoices"]),
        ("Verified Clean Invoices", summary["verified_count"]),
        ("Flagged Anomalies", summary["anomaly_count"]),
        ("Duplicate Invoices Detected", summary["duplicate_count"]),
        ("Arithmetic Mismatches", summary["math_mismatch_count"]),
        ("Verified Ledger Value (USD)", summary["total_verified_value"]),
    ]:
        ws_sum.append([label, val])
    _autofit(ws_sum)

    ws_all = wb.create_sheet("All Invoices")
    _style_header(ws_all, headers)
    for r in records:
        ws_all.append(
            [
                r.file_name,
                r.invoice_number,
                r.vendor,
                r.issue_date,
                r.due_date,
                r.currency,
                r.subtotal,
                r.tax,
                r.total,
                r.expected_total,
                r.status,
                r.notes,
            ]
        )
    _autofit(ws_all)

    ws_anom = wb.create_sheet("Anomalies & Duplicates")
    _style_header(ws_anom, headers)
    for r in records:
        if r.status != "VERIFIED":
            ws_anom.append(
                [
                    r.file_name,
                    r.invoice_number,
                    r.vendor,
                    r.issue_date,
                    r.due_date,
                    r.currency,
                    r.subtotal,
                    r.tax,
                    r.total,
                    r.expected_total,
                    r.status,
                    r.notes,
                ]
            )
    _autofit(ws_anom)

    wb.save(xlsx_path)
    return xlsx_path, csv_path, json_path


def main() -> None:
    """CLI entry point for extracting PDF invoices and exporting reports."""
    base_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Extract and validate PDF invoices.")
    parser.add_argument("--input-dir", type=Path, default=base_dir / "sample_pdfs")
    parser.add_argument("--output-dir", type=Path, default=base_dir / "reports")
    args = parser.parse_args()

    records = process_invoice_directory(args.input_dir)
    summary = summarize_invoices(records)
    xlsx_path, csv_path, json_path = export_ledger(records, args.output_dir)

    print(
        f"Processed {summary['total_invoices']} PDFs -> "
        f"{summary['verified_count']} verified, {summary['anomaly_count']} anomalies flagged."
    )
    print(f"Excel: {xlsx_path}")
    print(f"CSV:   {csv_path}")
    print(f"JSON:  {json_path}")


if __name__ == "__main__":
    main()
