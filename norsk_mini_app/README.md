# NorskLearn — Telegram Mini App for Learning Norwegian (A1–C1)

Interactive Telegram Mini App (**FastAPI + SQLite + `aiogram 3` + `APScheduler` + Neural TTS**) for learning Norwegian (Bokmål) from **A1 to C1** with full **Ukrainian (UA)**, **Russian (RU)**, and **English (EN)** localization.

## Highlights
- **Structured CEFR Progression (`A1 → A2 → B1 → B2 → C1`):** levels unlock progressively after completing reading quizzes (75%+ threshold), grammar lessons, and graded practice packs.
- **Rich Curated Dataset:**
  - **377 unique Bokmål words** with IPA pronunciation, full inflections, frequency tags (`top-500`, `top-1000`, `B1–B2`), articles (`en / ei / et`), and infinitive markers (`å`);
  - **113 full-paradigm verbs** (`infinitiv`, `presens`, `preteritum`, `perfektum`) with a tense usage guide and **Preteritum vs Perfektum** time-marker mini-quiz;
  - **100 reading texts** (`20` per level) with tap-to-translate word drawer, font sizing (`A− / A+`), and contextual quizzes;
  - **53 grammar lessons** covering V2, subordinate clauses (`leddsetning`), double definiteness, `sin/si/sitt/sine`, `s-passiv / bli-passiv`, and compound nouns;
  - **55 progressive practice packs** (`550` graded questions across Easy → Medium → Hard) with `ei`/`en` Bokmål equivalence.
- **Interactive Trainers & Mini-Games:**
  - **V2 Word Order**, **Noun Form Builder**, **Spot the Error**, **Clause Transform**, **Dictation** (numbers, prices, time, dates), **Cloze**, **Question/Negation Drills**;
  - **Gender Trainer** (`en / ei / et`, 3 unlockable levels), **Match Pairs**, **60s Sprint**, **Mistake Bank**, **Real Speech & Dialects**, **Norskprøven Simulator** (timer + auto-checking connectors), and **Branching Life-in-Norway Dialogs**;
  - **SRS Flashcards** with due-date scheduling and **Flip / Type-word** modes.
- **Neural Norwegian Audio (`/api/tts`):** cached `nb-NO-PernilleNeural` synthesis via `edge-tts` with atomic disk caching, fast cloud MP3 fallback, voice & speed selector, and automatic cancellation on navigation.
- **Auth & Telegram Bot Launcher:** email/password registration (salted PBKDF2-SHA256), optional Google Sign-In, JSON backup export/import, `/streak` command, and daily `APScheduler` reminders (`Europe/Oslo`, auto-detected `ru / uk / en`).

## Run Locally
```powershell
# 1. Start the FastAPI Mini App
.venv\Scripts\uvicorn.exe norsk_mini_app.app:app --reload
# Open http://127.0.0.1:8000

# 2. (Optional) Start the Telegram launcher & reminder bot
# Copy .env.example to .env and set BOT_TOKEN + HTTPS WEBAPP_URL
.venv\Scripts\python.exe norsk_mini_app\bot.py
```

## Tests
```powershell
.venv\Scripts\python.exe -m pytest norsk_mini_app\test_app.py -v
```
