"""Scrape paginated product catalogs (offline HTML or live URL), clean/deduplicate, and export."""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

RATING_MAP: dict[str, int] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
}

_PRICE_PATTERN = re.compile(r"([0-9]+(?:\.[0-9]+)?)")
_HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_HEADER_FONT = Font(color="FFFFFF", bold=True)
_SUBHEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")


@dataclass(frozen=True)
class ProductRecord:
    """Normalized catalog product entry."""

    title: str
    price_gbp: float
    rating: int
    in_stock: bool
    availability_text: str
    product_url: str


def _parse_price(raw_price: str) -> float:
    """Extract a positive numeric price from raw currency text."""
    match = _PRICE_PATTERN.search(raw_price)
    if not match:
        raise ValueError(f"Could not parse numeric price from: {raw_price!r}")
    return round(float(match.group(1)), 2)


def _parse_rating(classes: list[str] | None) -> int:
    """Convert star-rating CSS class word ('One'..'Five') to integer 1..5."""
    if not classes:
        return 0
    for cls in classes:
        lower = cls.strip().lower()
        if lower in RATING_MAP:
            return RATING_MAP[lower]
    return 0


def parse_catalog_html(html: str, base_url: str) -> tuple[list[ProductRecord], str | None]:
    """Parse one catalog HTML page into ProductRecord items and an optional next-page reference."""
    soup = BeautifulSoup(html, "html.parser")
    products: list[ProductRecord] = []

    for pod in soup.select("article.product_pod"):
        link = pod.select_one("h3 a")
        if link is None:
            continue

        title = (link.get("title") or link.get_text(strip=True)).strip()
        href = (link.get("href") or "").strip()
        product_url = urljoin(base_url, href) if base_url.startswith(("http://", "https://")) else href

        price_el = pod.select_one(".price_color")
        if price_el is None:
            continue
        price_gbp = _parse_price(price_el.get_text(strip=True))

        rating_el = pod.select_one("p.star-rating")
        rating = _parse_rating(rating_el.get("class") if rating_el else None)

        avail_el = pod.select_one(".availability")
        availability_text = avail_el.get_text(" ", strip=True) if avail_el else "Unknown"
        in_stock = "in stock" in availability_text.lower()

        products.append(
            ProductRecord(
                title=title,
                price_gbp=price_gbp,
                rating=rating,
                in_stock=in_stock,
                availability_text=availability_text,
                product_url=product_url,
            )
        )

    next_link = soup.select_one("ul.pager li.next a")
    next_href = next_link.get("href").strip() if next_link and next_link.get("href") else None
    if next_href and base_url.startswith(("http://", "https://")):
        next_href = urljoin(base_url, next_href)

    return products, next_href


def scrape_offline(pages_dir: Path, start_file: str = "page-1.html") -> list[ProductRecord]:
    """Follow local HTML pagination starting from pages_dir/start_file."""
    if not pages_dir.exists():
        raise FileNotFoundError(f"Offline sample pages directory not found: {pages_dir}")

    all_records: list[ProductRecord] = []
    visited: set[Path] = set()
    current_path: Path | None = pages_dir / start_file

    while current_path is not None:
        resolved = current_path.resolve()
        if resolved in visited:
            break
        if not resolved.exists():
            raise FileNotFoundError(f"Referenced catalog page missing: {resolved}")
        visited.add(resolved)

        html = resolved.read_text(encoding="utf-8")
        page_records, next_href = parse_catalog_html(html, base_url=resolved.parent.as_posix())
        all_records.extend(page_records)

        current_path = (resolved.parent / next_href) if next_href else None

    return all_records


def scrape_live(
    start_url: str,
    max_pages: int = 3,
    delay_seconds: float = 0.5,
    timeout_seconds: float = 15.0,
) -> list[ProductRecord]:
    """Politely scrape up to max_pages from a live public catalog URL."""
    session = requests.Session()
    session.headers.update({"User-Agent": "CatalogScraper/1.0"})

    all_records: list[ProductRecord] = []
    visited: set[str] = set()
    current_url: str | None = start_url

    for page_idx in range(max_pages):
        if current_url is None or current_url in visited:
            break
        visited.add(current_url)

        response = session.get(current_url, timeout=timeout_seconds)
        response.raise_for_status()
        response.encoding = response.apparent_encoding or "utf-8"

        page_records, next_url = parse_catalog_html(response.text, base_url=current_url)
        all_records.extend(page_records)
        current_url = next_url

        if current_url and page_idx + 1 < max_pages and delay_seconds > 0:
            time.sleep(delay_seconds)

    return all_records


def clean_and_deduplicate(records: list[ProductRecord]) -> list[ProductRecord]:
    """Normalize whitespace, validate positive pricing, and deduplicate by (title, url)."""
    seen_keys: set[tuple[str, str]] = set()
    cleaned: list[ProductRecord] = []

    for rec in records:
        norm_title = re.sub(r"\s+", " ", rec.title).strip()
        norm_url = rec.product_url.strip()
        if not norm_title or rec.price_gbp <= 0:
            continue

        dedup_key = (norm_title.lower(), norm_url.lower())
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        cleaned.append(
            ProductRecord(
                title=norm_title,
                price_gbp=round(rec.price_gbp, 2),
                rating=rec.rating,
                in_stock=rec.in_stock,
                availability_text=re.sub(r"\s+", " ", rec.availability_text).strip(),
                product_url=norm_url,
            )
        )

    return cleaned


def _autofit_columns(ws, max_width: int = 60) -> None:
    """Adjust column widths to fit worksheet values."""
    for col_cells in ws.columns:
        col_letter = get_column_letter(col_cells[0].column)
        longest = max(len(str(c.value or "")) for c in col_cells)
        ws.column_dimensions[col_letter].width = min(max(longest + 3, 12), max_width)


def _style_header(ws, headers: list[str]) -> None:
    """Append and style a frozen header row."""
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.freeze_panes = "A2"


def export_outputs(records: list[ProductRecord], output_dir: Path) -> tuple[Path, Path, Path]:
    """Export cleaned catalog records to styled Excel (.xlsx), CSV, and JSONL files."""
    output_dir.mkdir(parents=True, exist_ok=True)
    xlsx_path = output_dir / "catalog_report.xlsx"
    csv_path = output_dir / "catalog_report.csv"
    jsonl_path = output_dir / "catalog_report.jsonl"

    headers = ["Title", "Price (GBP)", "Rating (1-5)", "In Stock", "Availability", "Product URL"]

    # CSV
    with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        for rec in records:
            writer.writerow(
                [
                    rec.title,
                    f"{rec.price_gbp:.2f}",
                    rec.rating,
                    "Yes" if rec.in_stock else "No",
                    rec.availability_text,
                    rec.product_url,
                ]
            )

    # JSONL
    with jsonl_path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(asdict(rec), ensure_ascii=False) + "\n")

    # Excel Workbook
    wb = Workbook()
    ws_summary = wb.active
    ws_summary.title = "Summary"
    _style_header(ws_summary, ["Metric", "Value"])

    prices = [r.price_gbp for r in records]
    in_stock_count = sum(1 for r in records if r.in_stock)
    avg_price = round(sum(prices) / len(prices), 2) if prices else 0.0
    min_price = min(prices) if prices else 0.0
    max_price = max(prices) if prices else 0.0

    for label, val in [
        ("Total Unique Products", len(records)),
        ("In Stock", in_stock_count),
        ("Out of Stock", len(records) - in_stock_count),
        ("Average Price (GBP)", avg_price),
        ("Minimum Price (GBP)", min_price),
        ("Maximum Price (GBP)", max_price),
    ]:
        ws_summary.append([label, val])

    ws_summary.append([])
    ws_summary.append(["Star Rating", "Product Count"])
    sub_row = ws_summary.max_row
    for col_idx in (1, 2):
        cell = ws_summary.cell(row=sub_row, column=col_idx)
        cell.fill = _SUBHEADER_FILL
        cell.font = Font(bold=True)

    rating_counts = Counter(r.rating for r in records)
    for stars in range(5, 0, -1):
        ws_summary.append([f"{stars} Star(s)", rating_counts.get(stars, 0)])
    _autofit_columns(ws_summary)

    ws_products = wb.create_sheet("Products")
    _style_header(ws_products, headers)
    for rec in records:
        ws_products.append(
            [
                rec.title,
                rec.price_gbp,
                rec.rating,
                "Yes" if rec.in_stock else "No",
                rec.availability_text,
                rec.product_url,
            ]
        )
    for row_idx in range(2, ws_products.max_row + 1):
        ws_products.cell(row=row_idx, column=2).number_format = "0.00"
    _autofit_columns(ws_products)

    wb.save(xlsx_path)
    return xlsx_path, csv_path, jsonl_path


def main() -> None:
    """CLI entry point for offline or live catalog scraping."""
    base_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Scrape a paginated product catalog and export Excel, CSV, and JSONL reports."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--offline",
        action="store_true",
        help="Scrape local sample HTML pages (default mode).",
    )
    mode_group.add_argument(
        "--live",
        action="store_true",
        help="Scrape live public catalog URL with polite delay.",
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=base_dir / "sample_pages",
        help="Directory with offline HTML pages.",
    )
    parser.add_argument(
        "--url",
        type=str,
        default="https://books.toscrape.com/",
        help="Start URL for --live mode.",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=2,
        help="Maximum pages to fetch in --live mode.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=base_dir / "output",
        help="Directory for exported Excel/CSV/JSONL reports.",
    )
    args = parser.parse_args()

    if args.live:
        raw_records = scrape_live(args.url, max_pages=args.max_pages)
    else:
        raw_records = scrape_offline(args.input_dir)

    cleaned = clean_and_deduplicate(raw_records)
    xlsx_path, csv_path, jsonl_path = export_outputs(cleaned, args.output_dir)

    removed_dups = len(raw_records) - len(cleaned)
    print(
        f"Scraped {len(raw_records)} raw rows -> {len(cleaned)} unique products "
        f"({removed_dups} duplicate(s) removed)."
    )
    print(f"Excel: {xlsx_path}")
    print(f"CSV:   {csv_path}")
    print(f"JSONL: {jsonl_path}")


if __name__ == "__main__":
    main()
