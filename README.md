# Python Automation & Data Processing Projects

Two modular Python projects for automated file organization, web data extraction, and structured Excel/CSV/JSONL reporting.

## Projects

### 1. Automated File Organizer & Excel Audit Report (`file_organizer/`)
Automatically sorts large collections of files (such as vehicle templates or media assets) into structured `Make/Model` directories, normalizes brand aliases (`Chevy` -> `Chevrolet`, `VW` -> `Volkswagen`, `MB`/`Merc` -> `Mercedes-Benz`), preserves all duplicates without overwriting, isolates non-vehicle items into `General/`, and produces a styled 3-sheet Excel audit workbook (`Summary`, `All Files`, `Needs Review`) plus a matching CSV report.

- **Key stack:** Python 3.14, `pathlib`, `re`, `shutil`, `openpyxl`, `csv`, `pytest`
- **Run sample generator & organizer:**
  ```powershell
  .venv\Scripts\python.exe -m file_organizer.generate_sample_files
  .venv\Scripts\python.exe -m file_organizer.organizer --clean-output
  ```

### 2. Public Web Catalog Scraper & Data Cleaner (`catalog_scraper/`)
Extracts paginated product catalog listings (supporting both offline HTML testing and live HTTP scraping with polite rate limiting), parses prices, ratings, and stock flags, removes duplicates, and exports clean datasets to a styled 2-sheet Excel workbook (`Summary`, `Products`), CSV, and JSONL.

- **Key stack:** Python 3.14, `requests`, `beautifulsoup4`, `openpyxl`, `json`, `csv`, `pytest`
- **Run offline demo:**
  ```powershell
  .venv\Scripts\python.exe -m catalog_scraper.scraper --offline
  ```
- **Run live demo (against `books.toscrape.com`):**
  ```powershell
  .venv\Scripts\python.exe -m catalog_scraper.scraper --live --url https://books.toscrape.com/ --max-pages 2
  ```

## Setup & Tests

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pytest -v
```
