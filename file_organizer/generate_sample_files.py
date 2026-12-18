"""Generate realistic sample vehicle template and general files for testing."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

SAMPLE_FILES: list[tuple[str, str]] = [
    # Brand aliases
    ("Chevy_Camaro_2022.svg", "SVG template: Chevrolet Camaro 2022"),
    ("chevy-silverado-1500-2021.pdf", "PDF blueprint: Chevrolet Silverado 1500 2021"),
    ("Chevy_Tahoe_2023.dxf", "DXF template: Chevrolet Tahoe 2023"),
    ("chevy_equinox_2020.svg", "SVG template: Chevrolet Equinox 2020"),
    ("VW_Golf_GTI_2023.dxf", "DXF template: Volkswagen Golf GTI 2023"),
    ("vw_passat_2020.svg", "SVG template: Volkswagen Passat 2020"),
    ("vw-tiguan-2022.pdf", "PDF template: Volkswagen Tiguan 2022"),
    ("MB_Sprinter_2024.svg", "SVG template: Mercedes-Benz Sprinter 2024"),
    ("Merc_E350_2019.ai", "AI template: Mercedes-Benz E350 2019"),
    ("Mercedes-Benz_C300_2022.pdf", "PDF template: Mercedes-Benz C300 2022"),
    ("Mercedes_GLE_2023.svg", "SVG template: Mercedes-Benz GLE 2023"),
    ("Beemer_X5_2021.svg", "SVG template: BMW X5 2021"),
    ("bimmer-3-series-2022.dxf", "DXF template: BMW 3 Series 2022"),
    ("BMW_M3_2023.dxf", "DXF template: BMW M3 2023"),
    # Standard brands & multi-word models
    ("Toyota_Camry_2024.svg", "SVG template: Toyota Camry 2024"),
    ("Toyota_Land_Cruiser_2022.pdf", "PDF template: Toyota Land Cruiser 2022"),
    ("Toyota_RAV4_2023.svg", "SVG template: Toyota RAV4 2023"),
    ("toyota-corolla-2021.ai", "AI template: Toyota Corolla 2021"),
    ("Ford_F-150_2023.svg", "SVG template: Ford F-150 2023"),
    ("Ford_Mustang_GT_2021.ai", "AI template: Ford Mustang GT 2021"),
    ("Ford_Explorer_2022.dxf", "DXF template: Ford Explorer 2022"),
    ("ford_bronco_2024.svg", "SVG template: Ford Bronco 2024"),
    ("Honda_Civic_2020.svg", "SVG template: Honda Civic 2020"),
    ("Honda_CR-V_2023.pdf", "PDF template: Honda CR-V 2023"),
    ("honda_accord_2022.svg", "SVG template: Honda Accord 2022"),
    ("Tesla_Model_3_2024.svg", "SVG template: Tesla Model 3 2024"),
    ("Tesla_Model_Y_2023.pdf", "PDF template: Tesla Model Y 2023"),
    ("Jeep_Grand_Cherokee_2022.dxf", "DXF template: Jeep Grand Cherokee 2022"),
    ("Jeep_Wrangler_2023.svg", "SVG template: Jeep Wrangler 2023"),
    ("Audi_A4_2021.svg", "SVG template: Audi A4 2021"),
    ("Audi_Q7_2023.pdf", "PDF template: Audi Q7 2023"),
    ("Hyundai_Tucson_2023.pdf", "PDF template: Hyundai Tucson 2023"),
    ("Hyundai_Santa_Fe_2022.svg", "SVG template: Hyundai Santa Fe 2022"),
    ("Kia_Sportage_2022.svg", "SVG template: Kia Sportage 2022"),
    ("Kia_Telluride_2024.dxf", "DXF template: Kia Telluride 2024"),
    ("Nissan_Altima_2020.svg", "SVG template: Nissan Altima 2020"),
    ("Nissan_Rogue_2023.pdf", "PDF template: Nissan Rogue 2023"),
    # Duplicates and nested copies (must all be preserved without overwriting)
    ("Toyota_Camry_2024_copy.svg", "SVG copy: Toyota Camry 2024 copy"),
    ("Chevy_Camaro_2022 (1).svg", "SVG duplicate: Chevrolet Camaro 2022 (1)"),
    ("batch2/Toyota_Camry_2024.svg", "SVG nested batch2: Toyota Camry 2024"),
    ("batch2/Ford_F-150_2023.svg", "SVG nested batch2: Ford F-150 2023"),
    # Non-vehicle general files
    ("company_logo.png", "General asset: company logo"),
    ("order_notes.txt", "General asset: order processing notes"),
    ("universal_banner_template.svg", "General asset: universal banner"),
    ("color_chart.pdf", "General asset: vinyl color chart"),
    # Ambiguous / unknown-model files for the Needs Review sheet
    ("Ford_UnknownPrototype_2025.svg", "Ambiguous Ford prototype file"),
    ("mystery_cut_file_99.dxf", "Unknown uncategorized cut file"),
]


def generate_sample_files(target_dir: Path, reset: bool = True) -> list[Path]:
    """Create realistic sample files inside target_dir and return created paths."""
    if reset and target_dir.exists():
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    created: list[Path] = []
    for rel_path, content in SAMPLE_FILES:
        file_path = target_dir / rel_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content + "\n", encoding="utf-8")
        created.append(file_path)
    return created


def main() -> None:
    """CLI entry point for generating sample input files."""
    parser = argparse.ArgumentParser(
        description="Generate sample vehicle template files for file_organizer."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "sample_input",
        help="Target directory for generated sample files.",
    )
    args = parser.parse_args()
    created = generate_sample_files(args.output)
    print(f"Generated {len(created)} sample files in: {args.output}")


if __name__ == "__main__":
    main()
