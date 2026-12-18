"""Unit tests for file_organizer."""

from __future__ import annotations

import csv
from pathlib import Path

from openpyxl import load_workbook

from file_organizer.organizer import organize_files, parse_filename, write_reports


def test_brand_alias_normalization() -> None:
    """Ensure common brand aliases map to canonical manufacturer names."""
    chevy = parse_filename("Chevy_Camaro_2022.svg")
    assert chevy.make == "Chevrolet"
    assert chevy.model == "Camaro"
    assert chevy.year == "2022"
    assert chevy.confidence == "high"

    vw = parse_filename("VW_Golf_GTI_2023.dxf")
    assert vw.make == "Volkswagen"
    assert vw.model == "Golf GTI"
    assert vw.confidence == "high"

    mb = parse_filename("MB_Sprinter_2024.svg")
    assert mb.make == "Mercedes-Benz"
    assert mb.model == "Sprinter"
    assert mb.confidence == "high"


def test_multi_word_model_matching() -> None:
    """Ensure hyphenated and multi-word vehicle models match intact."""
    f150 = parse_filename("Ford_F-150_2023.svg")
    assert f150.make == "Ford"
    assert f150.model == "F-150"

    cruiser = parse_filename("Toyota_Land_Cruiser_2022.pdf")
    assert cruiser.make == "Toyota"
    assert cruiser.model == "Land Cruiser"


def test_non_vehicle_fallback() -> None:
    """Non-vehicle files should route into General with low confidence."""
    parsed = parse_filename("company_logo.png")
    assert parsed.make == "General"
    assert parsed.model is None
    assert parsed.confidence == "low"


def test_organize_preserves_duplicates_and_writes_reports(tmp_path: Path) -> None:
    """Nested duplicate files must both survive without overwriting and match report counts."""
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    report_dir = tmp_path / "reports"

    (input_dir / "batch2").mkdir(parents=True)
    (input_dir / "Toyota_Camry_2024.svg").write_text("file A", encoding="utf-8")
    (input_dir / "batch2" / "Toyota_Camry_2024.svg").write_text("file B", encoding="utf-8")
    (input_dir / "Chevy_Camaro_2022.svg").write_text("file C", encoding="utf-8")
    (input_dir / "company_logo.png").write_text("logo", encoding="utf-8")
    (input_dir / "Ford_UnknownPrototype_2025.svg").write_text("proto", encoding="utf-8")

    records = organize_files(input_dir, output_dir)
    assert len(records) == 5

    camry_dir = output_dir / "Toyota" / "Camry"
    camry_files = sorted(p.name for p in camry_dir.iterdir())
    assert camry_files == ["Toyota_Camry_2024.svg", "Toyota_Camry_2024__dup1.svg"]
    assert (output_dir / "Chevrolet" / "Camaro" / "Chevy_Camaro_2022.svg").exists()
    assert (output_dir / "General" / "company_logo.png").exists()

    xlsx_path, csv_path = write_reports(records, report_dir)
    assert xlsx_path.exists()
    assert csv_path.exists()

    wb = load_workbook(xlsx_path)
    assert wb.sheetnames == ["Summary", "All Files", "Needs Review"]
    assert wb["All Files"].max_row == 6  # 1 header + 5 records
    assert wb["Needs Review"].max_row == 3  # 1 header + company_logo + Ford_UnknownPrototype

    with csv_path.open("r", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    assert len(rows) == 6
