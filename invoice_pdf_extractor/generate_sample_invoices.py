"""Generate realistic multi-vendor sample PDF invoices (including duplicate & math-mismatch cases)."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

SAMPLE_INVOICES: list[dict[str, object]] = [
    {
        "filename": "inv_101_nordic_cloud.pdf",
        "invoice_number": "INV-2026-101",
        "vendor": "Nordic Cloud Hosting AS",
        "issue_date": "2026-12-01",
        "due_date": "2026-12-15",
        "currency": "USD",
        "line_item": "Managed Kubernetes Cluster & Backup Storage",
        "subtotal": 480.00,
        "tax": 72.00,
        "total": 552.00,
    },
    {
        "filename": "inv_102_apex_logistics.pdf",
        "invoice_number": "INV-2026-102",
        "vendor": "Apex Freight & Logistics Ltd",
        "issue_date": "2026-12-03",
        "due_date": "2026-12-17",
        "currency": "USD",
        "line_item": "Regional Courier Batch Fulfillment (42 parcels)",
        "subtotal": 1250.00,
        "tax": 187.50,
        "total": 1437.50,
    },
    {
        "filename": "inv_103_brightline_design.pdf",
        "invoice_number": "INV-2026-103",
        "vendor": "Brightline Creative Studio",
        "issue_date": "2026-12-05",
        "due_date": "2026-12-19",
        "currency": "USD",
        "line_item": "Product Catalog Photography & Retouching",
        "subtotal": 640.00,
        "tax": 64.00,
        "total": 704.00,
    },
    {
        "filename": "inv_104_harbor_supplies.pdf",
        "invoice_number": "INV-2026-104",
        "vendor": "Harbor Office Supplies Inc",
        "issue_date": "2026-12-07",
        "due_date": "2026-12-21",
        "currency": "USD",
        "line_item": "Thermal Labels & Packing Materials",
        "subtotal": 310.00,
        "tax": 31.00,
        "total": 341.00,
    },
    {
        "filename": "inv_104_harbor_supplies_reissue.pdf",
        "invoice_number": "INV-2026-104",
        "vendor": "Harbor Office Supplies Inc",
        "issue_date": "2026-12-07",
        "due_date": "2026-12-21",
        "currency": "USD",
        "line_item": "Thermal Labels & Packing Materials (Resent Copy)",
        "subtotal": 310.00,
        "tax": 31.00,
        "total": 341.00,
    },
    {
        "filename": "inv_105_vertex_security.pdf",
        "invoice_number": "INV-2026-105",
        "vendor": "Vertex Cyber Audit Group",
        "issue_date": "2026-12-09",
        "due_date": "2026-12-23",
        "currency": "USD",
        "line_item": "Quarterly Dependency & API Penetration Review",
        "subtotal": 950.00,
        "tax": 142.50,
        "total": 1092.50,
    },
    {
        "filename": "inv_106_metro_utilities.pdf",
        "invoice_number": "INV-2026-106",
        "vendor": "Metro Fiber & Telecom",
        "issue_date": "2026-12-10",
        "due_date": "2026-12-24",
        "currency": "USD",
        "line_item": "Dedicated Fiber Trunk & Static IP Block",
        "subtotal": 200.00,
        "tax": 25.00,
        "total": 245.00,  # Intentional +20.00 math mismatch for validation test
    },
    {
        "filename": "inv_107_clearview_analytics.pdf",
        "invoice_number": "INV-2026-107",
        "vendor": "ClearView Data Systems",
        "issue_date": "2026-12-12",
        "due_date": "2026-12-26",
        "currency": "USD",
        "line_item": "Warehouse ETL Connector Subscription",
        "subtotal": 720.00,
        "tax": 108.00,
        "total": 828.00,
    },
]


def render_invoice_pdf(out_path: Path, data: dict[str, object]) -> None:
    """Render a clean structured single-page PDF invoice."""
    c = canvas.Canvas(str(out_path), pagesize=letter)
    width, height = letter

    c.setFont("Helvetica-Bold", 18)
    c.drawString(56, height - 64, "INVOICE")

    c.setFont("Helvetica-Bold", 11)
    c.drawString(56, height - 102, f"Vendor: {data['vendor']}")
    c.setFont("Helvetica", 10.5)
    c.drawString(56, height - 122, f"Invoice Number: {data['invoice_number']}")
    c.drawString(56, height - 140, f"Issue Date: {data['issue_date']}")
    c.drawString(56, height - 158, f"Due Date: {data['due_date']}")
    c.drawString(56, height - 176, f"Currency: {data['currency']}")

    c.line(56, height - 202, width - 56, height - 202)
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(56, height - 224, "Description")
    c.drawRightString(width - 56, height - 224, "Amount")
    c.line(56, height - 234, width - 56, height - 234)

    c.setFont("Helvetica", 10.5)
    c.drawString(56, height - 258, str(data["line_item"]))
    c.drawRightString(width - 56, height - 258, f"{float(data['subtotal']):.2f}")

    c.line(56, height - 292, width - 56, height - 292)
    c.drawString(360, height - 318, f"Subtotal: {float(data['subtotal']):.2f}")
    c.drawString(360, height - 338, f"Tax: {float(data['tax']):.2f}")
    c.setFont("Helvetica-Bold", 11.5)
    c.drawString(360, height - 362, f"Total: {float(data['total']):.2f}")

    c.showPage()
    c.save()


def generate_sample_invoices(target_dir: Path, reset: bool = True) -> list[Path]:
    """Generate sample PDF invoices into target_dir."""
    if reset and target_dir.exists():
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    created: list[Path] = []
    for inv in SAMPLE_INVOICES:
        out_path = target_dir / str(inv["filename"])
        render_invoice_pdf(out_path, inv)
        created.append(out_path)
    return created


def main() -> None:
    """CLI entry point for generating sample PDF invoices."""
    parser = argparse.ArgumentParser(description="Generate sample PDF invoices for testing.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "sample_pdfs",
        help="Target folder for generated PDF files.",
    )
    args = parser.parse_args()
    files = generate_sample_invoices(args.output_dir)
    print(f"Generated {len(files)} sample PDF invoices in: {args.output_dir}")


if __name__ == "__main__":
    main()
