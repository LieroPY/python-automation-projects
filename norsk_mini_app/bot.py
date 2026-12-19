"""Telegram bot launcher for the NorskLearn Mini App (aiogram 3 + APScheduler)."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from norsk_mini_app.store import DEFAULT_DB_PATH, NorwegianRepository

logger = logging.getLogger(__name__)

# In-memory subscriptions filled automatically on /start (and optional REMIND_CHAT_IDS in .env)
SUBSCRIBED_USERS: dict[int, str] = {}

TEXTS: dict[str, dict[str, str]] = {
    "ru": {
        "welcome": (
            "<b>Velkommen til NorskLearn! 🇳🇴</b>\n\n"
            "• Интерактивное чтение (A1–C1) с переводом и формами слов по клику\n"
            "• Грамматика, тесты, глаголы, V2 и подготовка к Norskprøven\n"
            "• Двусторонний словарь NO ↔ UA / RU / EN + транскрипция и озвучка\n"
            "• Избранные слова ⭐ и карточки SRS\n\n"
            "Команда /streak — проверить серию дней и слова к повторению."
        ),
        "open_btn": "🚀 Открыть NorskLearn",
        "continue_btn": "🔥 Продолжить обучение",
        "streak_on": "🔥 <b>Серия дней: {days}</b>",
        "streak_zero": "🇳🇴 <b>Пора начать серию занятий!</b>",
        "remind_body": (
            "Зайди на 5 минут — повтори слова в SRS или пройди один Спринт на 60 секунд.\n"
            "⭐ Слов в избранном (SRS): <b>{starred}</b>"
        ),
    },
    "uk": {
        "welcome": (
            "<b>Velkommen til NorskLearn! 🇳🇴</b>\n\n"
            "• Інтерактивне читання (A1–C1) з перекладом і формами слів по кліку\n"
            "• Граматика, тести, дієслова, V2 та підготовка до Norskprøven\n"
            "• Двосторонній словник NO ↔ UA / RU / EN + транскрипція та озвучка\n"
            "• Обрані слова ⭐ та картки SRS\n\n"
            "Команда /streak — перевірити серію днів і слова для повторення."
        ),
        "open_btn": "🚀 Відкрити NorskLearn",
        "continue_btn": "🔥 Продовжити навчання",
        "streak_on": "🔥 <b>Серія днів: {days}</b>",
        "streak_zero": "🇳🇴 <b>Час почати серію занять!</b>",
        "remind_body": (
            "Зайди на 5 хвилин — повтори слова в SRS або пройди один Спринт на 60 секунд.\n"
            "⭐ Слів в обраному (SRS): <b>{starred}</b>"
        ),
    },
    "en": {
        "welcome": (
            "<b>Velkommen til NorskLearn! 🇳🇴</b>\n\n"
            "• Interactive reading (A1–C1) with tap-to-translate word forms\n"
            "• Grammar, quizzes, verbs, V2 word order, and Norskprøven prep\n"
            "• Two-way dictionary NO ↔ UA / RU / EN with IPA and audio\n"
            "• Starred words ⭐ and SRS flashcards\n\n"
            "Command /streak — check your streak and words to review."
        ),
        "open_btn": "🚀 Open NorskLearn",
        "continue_btn": "🔥 Continue learning",
        "streak_on": "🔥 <b>Day streak: {days}</b>",
        "streak_zero": "🇳🇴 <b>Time to start your streak!</b>",
        "remind_body": (
            "Take 5 minutes to review your SRS flashcards or play a 60s Sprint.\n"
            "⭐ Starred words (SRS): <b>{starred}</b>"
        ),
    },
}


def detect_lang(language_code: str | None) -> str:
    code = (language_code or "ru")[:2].lower()
    return code if code in TEXTS else "en"


def get_app_keyboard(webapp_url: str, lang: str = "ru", label_key: str = "open_btn") -> InlineKeyboardMarkup:
    pack = TEXTS.get(lang, TEXTS["en"])
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=pack[label_key], web_app=WebAppInfo(url=webapp_url))]
        ]
    )


def build_streak_reminder_text(repo: NorwegianRepository, user_id: str, lang: str = "ru") -> str:
    """Format a localized daily reminder with live streak and starred count from SQLite."""
    pack = TEXTS.get(lang, TEXTS["en"])
    streak = repo.get_streak_info(user_id)
    stats = repo.get_stats(user_id)
    days = int(streak.get("streak_days", 0))
    starred = int(stats.get("starred_count", 0))
    header = pack["streak_on"].format(days=days) if days > 0 else pack["streak_zero"]
    return f"{header}\n\n{pack['remind_body'].format(starred=starred)}"


def _load_dotenv_if_present() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    env_path = Path(__file__).resolve().parent / ".env"
    if env_path.exists():
        load_dotenv(env_path)


def _seed_env_subscribers() -> None:
    raw_ids = os.getenv("REMIND_CHAT_IDS", "").strip()
    default_lang = detect_lang(os.getenv("REMIND_DEFAULT_LANG", "ru"))
    if not raw_ids:
        return
    for item in raw_ids.split(","):
        if item.strip().isdigit():
            SUBSCRIBED_USERS.setdefault(int(item.strip()), default_lang)


def build_dispatcher(webapp_url: str, repo: NorwegianRepository | None = None) -> Dispatcher:
    dp = Dispatcher()
    store = repo or NorwegianRepository(db_path=DEFAULT_DB_PATH)

    @dp.message(CommandStart())
    async def cmd_start(message: Message) -> None:
        lang = detect_lang(message.from_user.language_code if message.from_user else "ru")
        SUBSCRIBED_USERS[message.chat.id] = lang
        await message.answer(
            TEXTS[lang]["welcome"],
            reply_markup=get_app_keyboard(webapp_url, lang, "open_btn"),
        )

    @dp.message(Command("streak"))
    async def cmd_streak(message: Message) -> None:
        lang = SUBSCRIBED_USERS.get(
            message.chat.id,
            detect_lang(message.from_user.language_code if message.from_user else "ru"),
        )
        uid = str(message.from_user.id) if message.from_user else "demo"
        await message.answer(
            build_streak_reminder_text(store, uid, lang),
            reply_markup=get_app_keyboard(webapp_url, lang, "continue_btn"),
        )

    return dp


async def send_daily_reminders(bot: Bot, repo: NorwegianRepository, webapp_url: str) -> None:
    logger.info("Sending daily reminders to %d users...", len(SUBSCRIBED_USERS))
    for chat_id, lang in list(SUBSCRIBED_USERS.items()):
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=build_streak_reminder_text(repo, str(chat_id), lang),
                reply_markup=get_app_keyboard(webapp_url, lang, "continue_btn"),
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to send reminder to %s: %s", chat_id, exc)


async def run_bot() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    _load_dotenv_if_present()
    token = os.getenv("BOT_TOKEN", "").strip()
    webapp_url = os.getenv("WEBAPP_URL", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN is not set. Copy .env.example to .env and add your token.")
    if not webapp_url.startswith("https://"):
        raise RuntimeError("WEBAPP_URL must be an HTTPS URL for Telegram Mini Apps.")

    _seed_env_subscribers()
    tz = os.getenv("REMIND_TZ", "Europe/Oslo").strip() or "Europe/Oslo"
    hour = int(os.getenv("REMIND_HOUR", "19"))
    minute = int(os.getenv("REMIND_MINUTE", "0"))

    repo = NorwegianRepository(db_path=DEFAULT_DB_PATH)
    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher(webapp_url, repo=repo)

    scheduler = AsyncIOScheduler(timezone=tz)
    scheduler.add_job(send_daily_reminders, "cron", hour=hour, minute=minute, args=[bot, repo, webapp_url])
    scheduler.start()

    logger.info("NorskLearn bot started (reminders at %02d:%02d %s)", hour, minute, tz)
    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)


if __name__ == "__main__":
    asyncio.run(run_bot())
