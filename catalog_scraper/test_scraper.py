"""Unit tests for catalog_scraper."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from openpyxl import load_workbook

from catalog_scraper.scraper import (
    clean_and_deduplicate,
    export_outputs,
    parse_catalog_html,
    scrape_offline,
)

SAMPLE_PAGES_DIR = Path(__file__).resolve().parent / "sample_pages"


def test_offline_pagination_and_deduplication() -> None:
    """Offline 2-page scrape should extract 12 raw rows and deduplicate down to 11 unique."""
    raw = scrape_offline(SAMPLE_PAGES_DIR)
    assert len(raw) == 12

    cleaned = clean_and_deduplicate(raw)
    assert len(cleaned) == 11


def test_price_and_rating_parsing() -> None:
    """Verify GBP price float parsing, star rating conversion, and availability flags."""
    html = (SAMPLE_PAGES_DIR / "page-1.html").read_text(encoding="utf-8")
    records, next_href = parse_catalog_html(html, base_url=SAMPLE_PAGES_DIR.as_posix())
    assert next_href == "page-2.html"
    assert len(records) == 6

    first = records[0]
    assert first.title == "A Light in the Attic"
    assert first.price_gbp == 51.77
    assert first.rating == 3
    assert first.in_stock is True

    fourth = records[3]
    assert fourth.title == "Sharp Objects"
    assert fourth.rating == 4
    assert fourth.in_stock is False


def test_export_outputs_formats(tmp_path: Path) -> None:
    """Verify generated Excel workbook, CSV, and JSONL outputs."""
    cleaned = clean_and_deduplicate(scrape_offline(SAMPLE_PAGES_DIR))
    xlsx_path, csv_path, jsonl_path = export_outputs(cleaned, tmp_path)

    assert xlsx_path.exists()
    assert csv_path.exists()
    assert jsonl_path.exists()

    wb = load_workbook(xlsx_path)
    assert wb.sheetnames == ["Summary", "Products"]
    assert wb["Products"].max_row == len(cleaned) + 1

    with csv_path.open("r", encoding="utf-8-sig") as fh:
        csv_rows = list(csv.reader(fh))
    assert len(csv_rows) == len(cleaned) + 1

    lines = jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == len(cleaned)
    parsed_first = json.loads(lines[0])
    assert parsed_first["title"] == "A Light in the Attic"
    assert parsed_first["price_gbp"] == 51.77
