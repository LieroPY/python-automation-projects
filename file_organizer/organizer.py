"""Organize vehicle template files into Make/Model folders and generate Excel/CSV audit reports."""

from __future__ import annotations

import argparse
import csv
import re
import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BRAND_ALIASES: dict[str, str] = {
    "chevy": "Chevrolet",
    "chevrolet": "Chevrolet",
    "vw": "Volkswagen",
    "volkswagen": "Volkswagen",
    "mb": "Mercedes-Benz",
    "merc": "Mercedes-Benz",
    "mercedes": "Mercedes-Benz",
    "mercedes benz": "Mercedes-Benz",
    "mercedes-benz": "Mercedes-Benz",
    "beemer": "BMW",
    "bimmer": "BMW",
    "bmw": "BMW",
    "toyota": "Toyota",
    "ford": "Ford",
    "honda": "Honda",
    "tesla": "Tesla",
    "jeep": "Jeep",
    "audi": "Audi",
    "hyundai": "Hyundai",
    "kia": "Kia",
    "nissan": "Nissan",
}

KNOWN_MODELS: dict[str, list[str]] = {
    "Chevrolet": ["Silverado 1500", "Silverado", "Camaro", "Equinox", "Tahoe", "Malibu"],
    "Volkswagen": ["Golf GTI", "Golf", "Passat", "Tiguan", "Jetta"],
    "Mercedes-Benz": ["Sprinter", "C300", "E350", "GLE", "GLC"],
    "BMW": ["3 Series", "5 Series", "M3", "X5", "X3"],
    "Toyota": ["Land Cruiser", "Camry", "Corolla", "RAV4", "Tacoma", "Tundra"],
    "Ford": ["Mustang GT", "F-150", "Mustang", "Explorer", "Bronco", "Escape"],
    "Honda": ["CR-V", "Civic", "Accord", "Pilot"],
    "Tesla": ["Model 3", "Model Y", "Model S", "Model X"],
    "Jeep": ["Grand Cherokee", "Wrangler", "Cherokee"],
    "Audi": ["A4", "A6", "Q5", "Q7"],
    "Hyundai": ["Santa Fe", "Tucson", "Elantra"],
    "Kia": ["Sportage", "Telluride", "Sorento"],
    "Nissan": ["Altima", "Rogue", "Sentra"],
}

_YEAR_PATTERN = re.compile(r"\b(19\d{2}|20\d{2})\b")
_COPY_SUFFIX_PATTERN = re.compile(r"(?:copy|\(\d+\))$", re.IGNORECASE)

_HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_HEADER_FONT = Font(color="FFFFFF", bold=True)
_SUBHEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")


@dataclass(frozen=True)
class ParsedFile:
    """Result of parsing a template filename into make, model, and confidence."""

    make: str
    model: str | None
    year: str | None
    confidence: str
    reason: str


@dataclass(frozen=True)
class OrganizedRecord:
    """Audit entry describing one processed file and its destination."""

    original_rel_path: str
    file_name: str
    make: str
    model: str
    year: str
    confidence: str
    is_duplicate: bool
    destination_rel_path: str
    reason: str


def _normalize_text(stem: str) -> str:
    """Convert filename stem separators into clean single spaces."""
    cleaned = re.sub(r"[_]+", " ", stem)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _extract_year(text: str) -> tuple[str | None, str]:
    """Extract a 4-digit model year if present and return remaining text."""
    match = _YEAR_PATTERN.search(text)
    if not match:
        return None, text
    year = match.group(1)
    without_year = (text[: match.start()] + " " + text[match.end() :]).strip()
    without_year = re.sub(r"\s+", " ", without_year)
    return year, without_year


def _match_brand(normalized_text: str) -> tuple[str | None, str]:
    """Match a brand alias anywhere in text, prioritizing longest aliases."""
    padded = f" {normalized_text.lower().replace('-', ' ')} "
    # Also check hyphenated text directly for tokens like 'Mercedes-Benz'
    raw_lower = normalized_text.lower()

    sorted_aliases = sorted(BRAND_ALIASES.keys(), key=len, reverse=True)
    for alias in sorted_aliases:
        pattern = re.compile(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", re.IGNORECASE)
        match = pattern.search(raw_lower)
        if match:
            remainder = (normalized_text[: match.start()] + " " + normalized_text[match.end() :]).strip()
            remainder = re.sub(r"^[\s\-]+|[\s\-]+$", "", remainder)
            remainder = re.sub(r"\s+", " ", remainder)
            return BRAND_ALIASES[alias], remainder

        if "-" not in alias:
            space_match = pattern.search(padded)
            if space_match:
                return BRAND_ALIASES[alias], normalized_text
    return None, normalized_text


def _match_model(make: str, remainder: str) -> tuple[str | None, str]:
    """Match a known vehicle model for the detected make."""
    candidates = sorted(KNOWN_MODELS.get(make, []), key=len, reverse=True)
    cleaned = remainder.replace("-", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    for model in candidates:
        model_space = model.replace("-", " ")
        pattern = re.compile(rf"(?<![a-z0-9]){re.escape(model_space)}(?![a-z0-9])", re.IGNORECASE)
        if pattern.search(cleaned):
            return model, "Matched canonical make and known model"
    return None, "Matched make, but model not in known catalog"


def parse_filename(filename: str) -> ParsedFile:
    """Parse a filename into canonical vehicle make, model, year, and confidence."""
    stem = Path(filename).stem
    normalized = _normalize_text(stem)
    year, without_year = _extract_year(normalized)
    without_copy = _COPY_SUFFIX_PATTERN.sub("", without_year).strip(" -_")

    make, remainder = _match_brand(without_copy)
    if make is None:
        return ParsedFile(
            make="General",
            model=None,
            year=year,
            confidence="low",
            reason="No recognized vehicle make in filename",
        )

    model, reason = _match_model(make, remainder)
    if model is not None:
        return ParsedFile(
            make=make,
            model=model,
            year=year,
            confidence="high",
            reason=reason,
        )

    # Fallback: extract leftover tokens as a candidate model, flagged for review
    cleaned_remainder = re.sub(r"[^A-Za-z0-9\-\s]", "", remainder).strip(" -")
    cleaned_remainder = re.sub(r"\s+", " ", cleaned_remainder)
    if cleaned_remainder:
        return ParsedFile(
            make=make,
            model=cleaned_remainder.title(),
            year=year,
            confidence="medium",
            reason="Unlisted model name inferred from filename; verify manually",
        )

    return ParsedFile(
        make="General",
        model=None,
        year=year,
        confidence="low",
        reason="Make detected without identifiable model",
    )


def _unique_destination(dest_dir: Path, filename: str) -> tuple[Path, bool]:
    """Return a non-colliding destination path so existing files are never overwritten."""
    candidate = dest_dir / filename
    if not candidate.exists():
        return candidate, False

    stem = Path(filename).stem
    suffix = Path(filename).suffix
    index = 1
    while True:
        alt = dest_dir / f"{stem}__dup{index}{suffix}"
        if not alt.exists():
            return alt, True
        index += 1


def organize_files(
    input_dir: Path,
    output_dir: Path,
    move: bool = False,
) -> list[OrganizedRecord]:
    """Organize all files under input_dir into Make/Model or General folders inside output_dir."""
    if not input_dir.exists() or not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")

    source_files = sorted(p for p in input_dir.rglob("*") if p.is_file())
    output_dir.mkdir(parents=True, exist_ok=True)

    records: list[OrganizedRecord] = []
    for src in source_files:
        parsed = parse_filename(src.name)
        if parsed.make == "General" or not parsed.model:
            target_folder = output_dir / "General"
            model_label = "-"
        else:
            target_folder = output_dir / parsed.make / parsed.model
            model_label = parsed.model

        target_folder.mkdir(parents=True, exist_ok=True)
        dest_path, is_dup = _unique_destination(target_folder, src.name)

        if move:
            shutil.move(str(src), str(dest_path))
        else:
            shutil.copy2(src, dest_path)

        records.append(
            OrganizedRecord(
                original_rel_path=src.relative_to(input_dir).as_posix(),
                file_name=src.name,
                make=parsed.make,
                model=model_label,
                year=parsed.year or "-",
                confidence=parsed.confidence,
                is_duplicate=is_dup,
                destination_rel_path=dest_path.relative_to(output_dir).as_posix(),
                reason=parsed.reason,
            )
        )

    # Integrity check: verify every source file produced an existing destination file
    if len(records) != len(source_files):
        raise RuntimeError(
            f"Count mismatch: {len(source_files)} input files vs {len(records)} organized records"
        )
    for rec in records:
        if not (output_dir / rec.destination_rel_path).exists():
            raise RuntimeError(f"Missing organized file: {rec.destination_rel_path}")

    return records


def _style_header_row(ws, headers: Iterable[str]) -> None:
    """Write and style a frozen header row on an openpyxl worksheet."""
    header_list = list(headers)
    ws.append(header_list)
    for col_idx in range(1, len(header_list) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.freeze_panes = "A2"


def _autofit_columns(ws, max_width: int = 55) -> None:
    """Adjust column widths based on cell content length."""
    for col_cells in ws.columns:
        col_letter = get_column_letter(col_cells[0].column)
        longest = max(len(str(c.value or "")) for c in col_cells)
        ws.column_dimensions[col_letter].width = min(max(longest + 3, 12), max_width)


def write_reports(records: list[OrganizedRecord], report_dir: Path) -> tuple[Path, Path]:
    """Write CSV and styled 3-sheet Excel audit reports into report_dir."""
    report_dir.mkdir(parents=True, exist_ok=True)
    csv_path = report_dir / "audit_report.csv"
    xlsx_path = report_dir / "audit_report.xlsx"

    fieldnames = [
        "Original Relative Path",
        "File Name",
        "Make",
        "Model",
        "Year",
        "Confidence",
        "Duplicate?",
        "Destination Relative Path",
        "Notes",
    ]

    with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(fieldnames)
        for rec in records:
            writer.writerow(
                [
                    rec.original_rel_path,
                    rec.file_name,
                    rec.make,
                    rec.model,
                    rec.year,
                    rec.confidence,
                    "Yes" if rec.is_duplicate else "No",
                    rec.destination_rel_path,
                    rec.reason,
                ]
            )

    wb = Workbook()

    # Sheet 1: Summary
    ws_summary = wb.active
    ws_summary.title = "Summary"
    _style_header_row(ws_summary, ["Metric", "Value"])

    needs_review = [r for r in records if r.confidence != "high"]
    general_count = sum(1 for r in records if r.make == "General")
    duplicate_count = sum(1 for r in records if r.is_duplicate)
    make_counts = Counter(r.make for r in records)

    summary_rows = [
        ("Total Input Files", len(records)),
        ("Total Organized Files", len(records)),
        ("Count Integrity Check", "PASS (100% matched)"),
        ("High-Confidence Categorized", len(records) - len(needs_review)),
        ("General Folder Files", general_count),
        ("Needs Manual Review", len(needs_review)),
        ("Collision-Renamed Duplicates Preserved", duplicate_count),
    ]
    for label, value in summary_rows:
        ws_summary.append([label, value])

    ws_summary.append([])
    ws_summary.append(["Breakdown by Make", "File Count"])
    header_row = ws_summary.max_row
    for col_idx in (1, 2):
        cell = ws_summary.cell(row=header_row, column=col_idx)
        cell.fill = _SUBHEADER_FILL
        cell.font = Font(bold=True)

    for make_name, count in sorted(make_counts.items(), key=lambda item: (-item[1], item[0])):
        ws_summary.append([make_name, count])
    _autofit_columns(ws_summary)

    # Sheet 2: All Files
    ws_all = wb.create_sheet("All Files")
    _style_header_row(ws_all, fieldnames)
    for rec in records:
        ws_all.append(
            [
                rec.original_rel_path,
                rec.file_name,
                rec.make,
                rec.model,
                rec.year,
                rec.confidence,
                "Yes" if rec.is_duplicate else "No",
                rec.destination_rel_path,
                rec.reason,
            ]
        )
    _autofit_columns(ws_all)

    # Sheet 3: Needs Review
    ws_review = wb.create_sheet("Needs Review")
    _style_header_row(ws_review, fieldnames)
    for rec in needs_review:
        ws_review.append(
            [
                rec.original_rel_path,
                rec.file_name,
                rec.make,
                rec.model,
                rec.year,
                rec.confidence,
                "Yes" if rec.is_duplicate else "No",
                rec.destination_rel_path,
                rec.reason,
            ]
        )
    _autofit_columns(ws_review)

    wb.save(xlsx_path)
    return xlsx_path, csv_path


def main() -> None:
    """CLI entry point for organizing files and generating reports."""
    base_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Organize vehicle template files into Make/Model folders with Excel audit reports."
    )
    parser.add_argument("--input", type=Path, default=base_dir / "sample_input", help="Source folder")
    parser.add_argument("--output", type=Path, default=base_dir / "sample_output", help="Destination folder")
    parser.add_argument("--report-dir", type=Path, default=base_dir / "reports", help="Report output folder")
    parser.add_argument("--move", action="store_true", help="Move files instead of copying them")
    parser.add_argument(
        "--clean-output",
        action="store_true",
        help="Remove existing output directory before organizing",
    )
    args = parser.parse_args()

    if args.clean_output and args.output.exists():
        shutil.rmtree(args.output)

    records = organize_files(args.input, args.output, move=args.move)
    xlsx_path, csv_path = write_reports(records, args.report_dir)

    review_count = sum(1 for r in records if r.confidence != "high")
    print(f"Organized {len(records)} files (0 lost, {review_count} flagged for manual review).")
    print(f"Excel report: {xlsx_path}")
    print(f"CSV report:   {csv_path}")


if __name__ == "__main__":
    main()
