# Python Automation, AI Workflows & Data Processing Projects

Six modular Python projects covering Telegram bots (`aiogram 3`), Telegram Mini Apps, FastAPI web dashboards, deterministic AI pricing guardrails, PDF invoice extraction, web scraping, automated creative generation, and Excel/CSV/JSON reporting.

## Projects

### 1. Automated File Organizer & Excel Audit Report (`file_organizer/`)
Sorts large collections of mixed files into structured `Make/Model` directories, normalizes brand aliases (`Chevy` -> `Chevrolet`, `VW` -> `Volkswagen`, `MB`/`Merc` -> `Mercedes-Benz`), preserves duplicates without overwriting, isolates non-vehicle assets into `General/`, and generates a styled 3-sheet Excel audit workbook (`Summary`, `All Files`, `Needs Review`) plus CSV.

```powershell
.venv\Scripts\python.exe -m file_organizer.generate_sample_files
.venv\Scripts\python.exe -m file_organizer.organizer --clean-output
```

### 2. Public Web Catalog Scraper & Data Cleaner (`catalog_scraper/`)
Extracts paginated catalog listings (offline HTML test mode + polite live HTTP scraping), parses pricing/ratings/stock availability, removes duplicates, and exports to Excel (`Summary`, `Products`), CSV, and JSONL.

```powershell
.venv\Scripts\python.exe -m catalog_scraper.scraper --offline
```

### 3. AI Sales Assistant & Deterministic Pricing Dashboard (`ai_sales_assistant/`)
FastAPI + SQLite sales automation workflow featuring a deterministic JSON rule-book pricing engine (zero-hallucination quotes with automatic manager escalation for custom jobs), structured intent routing, human-in-the-loop approval UI, idempotent email dispatch locks, and JSON event logging.

```powershell
.venv\Scripts\uvicorn.exe ai_sales_assistant.app:app --reload
```

### 4. PDF Invoice Extractor, Math Validator & Ledger API (`invoice_pdf_extractor/`)
Automated document processing pipeline using `pypdf`, FastAPI, and `openpyxl` to parse multi-vendor PDF invoices, validate `Subtotal + Tax = Total` arithmetic, detect duplicate invoice numbers, export 3-sheet Excel ledgers (`Summary KPIs`, `All Invoices`, `Anomalies & Duplicates`), and serve an interactive upload/analytics dashboard.

```powershell
.venv\Scripts\python.exe -m invoice_pdf_extractor.generate_sample_invoices
.venv\Scripts\python.exe -m invoice_pdf_extractor.extractor
.venv\Scripts\uvicorn.exe invoice_pdf_extractor.app:app --reload
```

### 5. Telegram Creative Order Bot & Auto-Fulfillment (`creomedia_bot/`)
Full-featured Telegram bot built with `aiogram 3`, SQLite, and `Pillow` for accepting advertising creative orders without paid no-code builders. Includes a multi-step FSM wizard (7 verticals, 4 formats, pricing, reference attachments, Back/Skip/Cancel navigation), internal balance & multi-network crypto payment verification (USDT TRC-20, TON, EVM/BEP-20, BTC), manager `/orders` dashboard with 1-click approve/reject controls, optional Make.com webhook integration, and automatic post-payment creative resizing and banner rendering (with optional OpenAI background generation).

```powershell
.venv\Scripts\python.exe creomedia_bot\bot.py
```

### 6. NorskLearn — Telegram Mini App for Learning Norwegian (`norsk_mini_app/`)
Full-stack Telegram Mini App built with FastAPI, SQLite, `aiogram 3`, and `APScheduler` supporting **UA / RU / EN** interfaces across CEFR levels **A1–C1**. Features **377 curated Bokmål words** with IPA and automatic `en/ei/et`/`å` display, **113 verbs**, **100 reading texts** with tap-to-translate quizzes (75% unlock threshold), **53 grammar lessons**, **55 graded practice packs** (550 questions), interactive trainers (V2 word order, noun builder, dictation, cloze, branching dialogs, gender trainer, 60s sprint, SRS flashcards), cached neural Norwegian TTS (`/api/tts`), PBKDF2 + optional Google Sign-In auth, and daily `Europe/Oslo` streak reminders via Telegram bot.

```powershell
.venv\Scripts\uvicorn.exe norsk_mini_app.app:app --reload
.venv\Scripts\python.exe norsk_mini_app\bot.py
```

## Setup & Tests

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pytest -v
```
