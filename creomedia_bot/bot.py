"""Telegram bot for ordering advertising creatives (aiogram 3.x)."""

from __future__ import annotations

import asyncio
import html
import logging
import sys
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

from creomedia_bot.config import Catalog, Settings, load_settings
from creomedia_bot.db import BotDatabase
from creomedia_bot.fulfillment import generate_order_creatives
from creomedia_bot.payments import request_payment_url

logger = logging.getLogger(__name__)
router = Router()


class OrderFlow(StatesGroup):
    vertical = State()
    creative_format = State()
    country_language = State()
    traffic_source = State()
    quantity = State()
    creative_size = State()
    ad_text = State()
    examples = State()
    comments = State()
    confirm = State()


class TopUpFlow(StatesGroup):
    amount = State()


class ManagerFlow(StatesGroup):
    message = State()


class CryptoProofFlow(StatesGroup):
    proof = State()


# ---------------------------------------------------------------------------
# Keyboards
# ---------------------------------------------------------------------------

def main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔥 Быстрый заказ", callback_data="menu:quick_order")],
            [InlineKeyboardButton(text="👨‍💼 Заказ через менеджера", callback_data="menu:manager")],
            [InlineKeyboardButton(text="💳 Пополнить баланс", callback_data="menu:topup")],
            [InlineKeyboardButton(text="📦 Мои заказы", callback_data="menu:orders")],
        ]
    )


def verticals_kb(catalog: Catalog) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=item["label"], callback_data=f"vert:{item['id']}")]
        for item in catalog.verticals
    ]
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def formats_kb(catalog: Catalog, vertical_id: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for item in catalog.formats:
        price = catalog.get_unit_price(vertical_id, item["id"])
        text = f"{item['label']} — {catalog.format_price(price)}"
        rows.append([InlineKeyboardButton(text=text, callback_data=f"fmt:{item['id']}")])
    rows.append(
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data="back:vertical"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def nav_kb(back_callback: str, skip_callback: str | None = None, skip_label: str = "⏭ Пропустить") -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if skip_callback:
        rows.append([InlineKeyboardButton(text=skip_label, callback_data=skip_callback)])
    rows.append(
        [
            InlineKeyboardButton(text="⬅️ Назад", callback_data=back_callback),
            InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def examples_kb(count: int) -> InlineKeyboardMarkup:
    done_label = f"✅ Готово (файлов: {count})" if count else "⏭ Пропустить"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=done_label, callback_data="examples:done")],
            [
                InlineKeyboardButton(text="⬅️ Назад", callback_data="back:ad_text"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel"),
            ],
        ]
    )


def confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить", callback_data="confirm:submit")],
            [
                InlineKeyboardButton(text="⬅️ Назад", callback_data="back:comments"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="flow:cancel"),
            ],
        ]
    )


def payment_choice_kb(
    order_id: int,
    balance_enough: bool,
    payment_url: str | None = None,
    has_wallets: bool = False,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if balance_enough:
        rows.append([InlineKeyboardButton(text="💰 Оплатить с баланса", callback_data=f"pay:balance:{order_id}")])
    if has_wallets:
        rows.append([InlineKeyboardButton(text="💎 Оплатить криптой", callback_data=f"pay:crypto:{order_id}")])
    if payment_url:
        rows.append([InlineKeyboardButton(text="💳 Перейти к оплате", url=payment_url)])
    elif not has_wallets:
        rows.append([InlineKeyboardButton(text="💳 Получить ссылку на оплату", callback_data=f"pay:link:{order_id}")])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def wallets_kb(settings: Settings, context_prefix: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"🪙 {w['label']}", callback_data=f"{context_prefix}:{w['id']}")]
        for w in settings.wallets
    ]
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _welcome_text(balance_str: str) -> str:
    return (
        "<b>Оформление заказа рекламного креатива</b>\n\n"
        "Выберите удобный способ:\n"
        "1️⃣ <b>Быстрый заказ через бота</b> — заполните ТЗ за несколько шагов.\n"
        "2️⃣ <b>Заказ через менеджера</b> — обсудим детали и поможем с ТЗ.\n"
        "3️⃣ <b>Пополнить баланс</b> — чтобы оплачивать заказы в 1 клик.\n\n"
        f"Ваш баланс: <b>{balance_str}</b>"
    )


def _render_summary(data: dict[str, Any], catalog: Catalog) -> str:
    examples = data.get("examples", [])
    examples_text = f"Прикреплены ({len(examples)} шт.)" if examples else "Нет"
    comments = data.get("comments", "") or "нет"
    unit_price = float(data["unit_price"])
    total_amount = float(data["total_amount"])

    return (
        "<b>✅ Подтверждение заказа:</b>\n\n"
        f"<b>Вертикаль:</b> {html.escape(str(data['vertical_label']))}\n"
        f"<b>Услуга:</b> {html.escape(str(data['format_label']))}\n"
        f"<b>Источник:</b> {html.escape(str(data['traffic_source']))}\n"
        f"<b>Страна/язык:</b> {html.escape(str(data['country_language']))}\n"
        f"<b>Размер креатива:</b> {html.escape(str(data['creative_size']))}\n"
        f"<b>Текст для креатива:</b> {html.escape(str(data['ad_text']))}\n"
        f"<b>Цена за 1 креатив:</b> {catalog.format_price(unit_price)}\n"
        f"<b>Количество креативов:</b> {data['quantity']}\n"
        f"<b>Итого к оплате:</b> <b>{catalog.format_price(total_amount)}</b>\n"
        f"<b>Примеры креативов:</b> {examples_text}\n"
        f"<b>Комментарий:</b> {html.escape(comments)}\n\n"
        "Что-то забыли? Можно вернуться назад или отменить заказ."
    )


async def _send_order_to_manager(
    bot: Bot,
    settings: Settings,
    catalog: Catalog,
    order: dict[str, Any],
    user_label: str,
    title: str,
) -> None:
    if not settings.manager_chat_id:
        return
    status_ru = {
        "awaiting_payment": "Ожидает оплаты",
        "paid": "Оплачен с баланса",
        "cancelled": "Отменён",
    }.get(order["status"], order["status"])
    text = (
        f"<b>{html.escape(title)} #{order['id']}</b>\n"
        f"Клиент: {html.escape(user_label)} (ID: <code>{order['user_id']}</code>)\n"
        f"Статус: <b>{status_ru}</b>\n\n"
        f"Вертикаль: {html.escape(order['vertical_label'])}\n"
        f"Услуга: {html.escape(order['format_label'])}\n"
        f"Источник: {html.escape(order['traffic_source'])}\n"
        f"Страна/язык: {html.escape(order['country_language'])}\n"
        f"Размер: {html.escape(order['creative_size'])}\n"
        f"Кол-во: {order['quantity']} × {catalog.format_price(order['unit_price'])} = "
        f"<b>{catalog.format_price(order['total_amount'])}</b>\n"
        f"Текст: {html.escape(order['ad_text'])}\n"
        f"Комментарий: {html.escape(order['comments'] or 'нет')}\n"
        f"Примеры: {len(order.get('examples', []))} шт."
    )
    try:
        await bot.send_message(settings.manager_chat_id, text)
        for item in order.get("examples", []):
            file_id = item.get("file_id")
            file_type = item.get("type")
            if not file_id:
                continue
            if file_type == "photo":
                await bot.send_photo(settings.manager_chat_id, file_id, caption=f"Пример к заказу #{order['id']}")
            elif file_type == "video":
                await bot.send_video(settings.manager_chat_id, file_id, caption=f"Пример к заказу #{order['id']}")
            elif file_type == "document":
                await bot.send_document(settings.manager_chat_id, file_id, caption=f"Пример к заказу #{order['id']}")
    except Exception as exc:
        logger.warning("Failed to notify manager chat %s: %s", settings.manager_chat_id, exc)


async def _download_order_source_images(bot: Bot, order: dict[str, Any]) -> list[bytes]:
    result: list[bytes] = []
    for item in order.get("examples", []):
        if item.get("type") != "photo" or not item.get("file_id"):
            continue
        try:
            tg_file = await bot.get_file(item["file_id"])
            if not tg_file.file_path:
                continue
            buf = await bot.download_file(tg_file.file_path)
            if buf:
                result.append(buf.read())
        except Exception as exc:
            logger.warning("Failed to download source image for order #%s: %s", order.get("id"), exc)
    return result


async def _run_auto_fulfillment(
    bot: Bot,
    db: BotDatabase,
    settings: Settings,
    order: dict[str, Any],
) -> None:
    fmt = str(order.get("format_id", ""))
    if fmt not in {"image", "resize"}:
        return

    output_dir = settings.db_path.parent / "generated"
    source_images = await _download_order_source_images(bot, order) if fmt == "resize" else None
    try:
        paths = await generate_order_creatives(
            order,
            output_dir=output_dir,
            source_images=source_images,
            openai_api_key=settings.openai_api_key,
        )
    except Exception as exc:
        logger.warning("Auto-fulfillment failed for order #%s: %s", order.get("id"), exc)
        return

    if not paths:
        return

    if settings.auto_send_to_client or not settings.manager_chat_id:
        for idx, path in enumerate(paths, start=1):
            await bot.send_document(
                order["user_id"],
                FSInputFile(path),
                caption=f"🎨 Готовый креатив #{idx} к заказу #{order['id']}",
            )
        db.update_order_status(order["id"], "completed")
        return

    # Default: send preview to manager for 1-click approval before delivering to client
    for idx, path in enumerate(paths, start=1):
        await bot.send_document(
            settings.manager_chat_id,
            FSInputFile(path),
            caption=f"Автогенерация #{idx} для заказа #{order['id']} ({order['format_label']})",
        )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Отправить клиенту", callback_data=f"mgr:deliver:{order['id']}"),
                InlineKeyboardButton(text="🔄 Переделать", callback_data=f"mgr:regen:{order['id']}"),
            ]
        ]
    )
    await bot.send_message(
        settings.manager_chat_id,
        f"Готово {len(paths)} файл(ов) по заказу <b>#{order['id']}</b>. Отправить клиенту?",
        reply_markup=kb,
    )


def _format_user_label(username: str | None, full_name: str | None) -> str:
    name = (full_name or "").strip() or "Пользователь"
    if username:
        return f"{name} (@{username})"
    return name


# ---------------------------------------------------------------------------
# Entry & Main Menu Handlers
# ---------------------------------------------------------------------------

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, db: BotDatabase, catalog: Catalog) -> None:
    await state.clear()
    user = message.from_user
    if user:
        db.upsert_user(user.id, user.username, user.full_name)
        bal = db.get_balance(user.id)
    else:
        bal = 0.0
    await message.answer(_welcome_text(catalog.format_price(bal)), reply_markup=main_menu_kb())


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, db: BotDatabase, catalog: Catalog) -> None:
    await state.clear()
    bal = db.get_balance(message.from_user.id) if message.from_user else 0.0
    await message.answer("Действие отменено.\n\n" + _welcome_text(catalog.format_price(bal)), reply_markup=main_menu_kb())


@router.message(Command("orders"))
async def cmd_admin_orders(message: Message, db: BotDatabase, settings: Settings, catalog: Catalog) -> None:
    if not message.from_user or not settings.manager_chat_id or message.from_user.id != settings.manager_chat_id:
        await message.answer("Эта команда доступна только менеджеру. Ваши заказы — в кнопке «📦 Мои заказы».")
        return

    orders = db.get_recent_orders(limit=15)
    if not orders:
        await message.answer("Заказов пока нет.")
        return

    status_map = {
        "awaiting_payment": "⏳ Ожидает оплаты",
        "paid": "✅ Оплачен",
        "cancelled": "❌ Отменён",
    }
    lines = ["<b>Последние заказы (все клиенты):</b>\n"]
    for order in orders:
        status_label = status_map.get(order["status"], order["status"])
        client_label = _format_user_label(order.get("client_username"), order.get("client_full_name"))
        lines.append(
            f"<b>#{order['id']}</b> · {status_label}\n"
            f"Клиент: {html.escape(client_label)} (<code>{order['user_id']}</code>)\n"
            f"{html.escape(order['vertical_label'])} / {html.escape(order['format_label'])} "
            f"— {order['quantity']} шт., <b>{catalog.format_price(order['total_amount'])}</b>\n"
            f"Дата: {order['created_at'][:16].replace('T', ' ')} UTC"
        )
    await message.answer("\n\n".join(lines))


@router.callback_query(F.data == "menu:home")
async def cb_home(call: CallbackQuery, state: FSMContext, db: BotDatabase, catalog: Catalog) -> None:
    await state.clear()
    bal = db.get_balance(call.from_user.id)
    await call.message.answer(_welcome_text(catalog.format_price(bal)), reply_markup=main_menu_kb())
    await call.answer()


@router.callback_query(F.data == "flow:cancel")
async def cb_cancel(call: CallbackQuery, state: FSMContext, db: BotDatabase, catalog: Catalog) -> None:
    await state.clear()
    bal = db.get_balance(call.from_user.id)
    await call.message.answer("Заказ отменён.\n\n" + _welcome_text(catalog.format_price(bal)), reply_markup=main_menu_kb())
    await call.answer()


@router.callback_query(F.data == "menu:orders")
async def cb_orders(call: CallbackQuery, db: BotDatabase, catalog: Catalog) -> None:
    orders = db.get_user_orders(call.from_user.id, limit=8)
    if not orders:
        await call.message.answer("У вас пока нет заказов.", reply_markup=main_menu_kb())
        await call.answer()
        return

    status_map = {
        "awaiting_payment": "⏳ Ожидает оплаты",
        "paid": "✅ Оплачен",
        "cancelled": "❌ Отменён",
    }
    lines = ["<b>Ваши последние заказы:</b>\n"]
    for order in orders:
        status_label = status_map.get(order["status"], order["status"])
        lines.append(
            f"<b>#{order['id']}</b> — {html.escape(order['vertical_label'])} / {html.escape(order['format_label'])} "
            f"({order['quantity']} шт., {catalog.format_price(order['total_amount'])}) · {status_label}"
        )
    await call.message.answer("\n".join(lines), reply_markup=main_menu_kb())
    await call.answer()


# ---------------------------------------------------------------------------
# Manager & Top-Up Flows
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "menu:manager")
async def cb_manager(call: CallbackQuery, state: FSMContext, settings: Settings) -> None:
    await state.set_state(ManagerFlow.message)
    await call.message.answer(
        f"Напишите ваш вопрос или краткое ТЗ — я передам его менеджеру ({html.escape(settings.manager_username)}).",
        reply_markup=nav_kb("menu:home"),
    )
    await call.answer()


@router.message(ManagerFlow.message)
async def msg_manager_forward(message: Message, state: FSMContext, bot: Bot, settings: Settings) -> None:
    await state.clear()
    user = message.from_user
    user_label = _format_user_label(user.username if user else None, user.full_name if user else None)
    if settings.manager_chat_id and user:
        try:
            await bot.send_message(
                settings.manager_chat_id,
                f"<b>Обращение к менеджеру</b>\nОт: {html.escape(user_label)} (ID: <code>{user.id}</code>)\n\n"
                f"{html.escape(message.text or message.caption or '(без текста)')}",
            )
        except Exception as exc:
            logger.warning("Failed to forward message to manager: %s", exc)

    await message.answer(
        f"Заявка передана менеджеру! Также можно написать напрямую: {html.escape(settings.manager_username)}",
        reply_markup=main_menu_kb(),
    )


@router.callback_query(F.data == "menu:topup")
async def cb_topup(call: CallbackQuery, state: FSMContext, db: BotDatabase, catalog: Catalog) -> None:
    bal = db.get_balance(call.from_user.id)
    await state.set_state(TopUpFlow.amount)
    await call.message.answer(
        f"Текущий баланс: <b>{catalog.format_price(bal)}</b>\n\n"
        f"Введите сумму пополнения (например, <code>50</code>):",
        reply_markup=nav_kb("menu:home"),
    )
    await call.answer()


@router.message(TopUpFlow.amount)
async def msg_topup_amount(
    message: Message,
    state: FSMContext,
    bot: Bot,
    settings: Settings,
    catalog: Catalog,
) -> None:
    raw = (message.text or "").strip().replace(",", ".").replace("$", "")
    try:
        amount = round(float(raw), 2)
    except ValueError:
        await message.answer("Введите корректное число (например, <code>50</code>).")
        return
    if amount <= 0 or amount > 10000:
        await message.answer("Сумма должна быть от 1 до 10000.")
        return

    await state.clear()
    user = message.from_user
    if settings.wallets:
        await message.answer(
            f"Выберите сеть для пополнения на <b>{catalog.format_price(amount)}</b>:",
            reply_markup=wallets_kb(settings, f"wtop:{amount:.2f}"),
        )
        return

    payload = {
        "type": "balance_topup",
        "user_id": user.id if user else None,
        "username": user.username if user else "",
        "amount": amount,
        "currency": catalog.currency,
    }
    payment_url = await request_payment_url(settings.topup_webhook_url, payload)
    if payment_url:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=f"💳 Оплатить {catalog.format_price(amount)}", url=payment_url)],
                [InlineKeyboardButton(text="🏠 Главное меню", callback_data="menu:home")],
            ]
        )
        await message.answer(
            f"Ссылка на пополнение баланса на <b>{catalog.format_price(amount)}</b> готова:",
            reply_markup=kb,
        )
        return

    if settings.manager_chat_id and user:
        user_label = _format_user_label(user.username, user.full_name)
        try:
            await bot.send_message(
                settings.manager_chat_id,
                f"<b>Запрос на пополнение баланса</b>\nОт: {html.escape(user_label)} "
                f"(ID: <code>{user.id}</code>)\nСумма: <b>{catalog.format_price(amount)}</b>",
            )
        except Exception as exc:
            logger.warning("Failed to notify manager about top-up: %s", exc)

    await message.answer(
        f"Запрос на пополнение <b>{catalog.format_price(amount)}</b> отправлен менеджеру "
        f"({html.escape(settings.manager_username)}). После оплаты баланс обновится.",
        reply_markup=main_menu_kb(),
    )


# ---------------------------------------------------------------------------
# Quick Order FSM
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "menu:quick_order")
async def cb_quick_order(call: CallbackQuery, state: FSMContext, catalog: Catalog) -> None:
    await state.clear()
    await state.set_state(OrderFlow.vertical)
    await call.message.answer(
        "Вы начали оформление заказа!\nВыберите подходящую <b>вертикаль</b>:",
        reply_markup=verticals_kb(catalog),
    )
    await call.answer()


@router.callback_query(F.data == "back:vertical")
async def cb_back_vertical(call: CallbackQuery, state: FSMContext, catalog: Catalog) -> None:
    await state.set_state(OrderFlow.vertical)
    await call.message.answer("Выберите <b>вертикаль</b>:", reply_markup=verticals_kb(catalog))
    await call.answer()


@router.callback_query(OrderFlow.vertical, F.data.startswith("vert:"))
async def cb_select_vertical(call: CallbackQuery, state: FSMContext, catalog: Catalog) -> None:
    vertical_id = call.data.split(":", 1)[1]
    try:
        vertical_label = catalog.get_vertical_label(vertical_id)
    except KeyError:
        await call.answer("Неизвестная вертикаль", show_alert=True)
        return
    await state.update_data(vertical_id=vertical_id, vertical_label=vertical_label)
    await state.set_state(OrderFlow.creative_format)
    await call.message.answer(
        f"Выберите формат рекламного креатива для <b>{html.escape(vertical_label)}</b>:",
        reply_markup=formats_kb(catalog, vertical_id),
    )
    await call.answer()


@router.callback_query(F.data == "back:format")
async def cb_back_format(call: CallbackQuery, state: FSMContext, catalog: Catalog) -> None:
    data = await state.get_data()
    vertical_id = data.get("vertical_id")
    if not vertical_id:
        await cb_back_vertical(call, state, catalog)
        return
    await state.set_state(OrderFlow.creative_format)
    await call.message.answer(
        f"Выберите формат рекламного креатива для <b>{html.escape(data['vertical_label'])}</b>:",
        reply_markup=formats_kb(catalog, vertical_id),
    )
    await call.answer()


@router.callback_query(OrderFlow.creative_format, F.data.startswith("fmt:"))
async def cb_select_format(call: CallbackQuery, state: FSMContext, catalog: Catalog) -> None:
    format_id = call.data.split(":", 1)[1]
    data = await state.get_data()
    vertical_id = data["vertical_id"]
    try:
        format_label = catalog.get_format_label(format_id)
        unit_price = catalog.get_unit_price(vertical_id, format_id)
    except KeyError:
        await call.answer("Неизвестный формат", show_alert=True)
        return

    await state.update_data(format_id=format_id, format_label=format_label, unit_price=unit_price)
    await state.set_state(OrderFlow.country_language)
    await call.message.answer(
        "Укажите <b>страну и язык</b> креатива (например: <code>DE / немецкий</code>):",
        reply_markup=nav_kb("back:format"),
    )
    await call.answer()


@router.callback_query(F.data == "back:country_language")
async def cb_back_country(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(OrderFlow.country_language)
    await call.message.answer(
        "Укажите <b>страну и язык</b> креатива (например: <code>DE / немецкий</code>):",
        reply_markup=nav_kb("back:format"),
    )
    await call.answer()


@router.message(OrderFlow.country_language)
async def msg_country_language(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if not text:
        await message.answer("Введите страну и язык текстом.")
        return
    await state.update_data(country_language=text)
    await state.set_state(OrderFlow.traffic_source)
    await message.answer(
        "Укажите, для какого <b>источника трафика</b> нужен креатив\n"
        "(Telegram, Facebook, Google или другой):",
        reply_markup=nav_kb("back:country_language"),
    )


@router.callback_query(F.data == "back:traffic_source")
async def cb_back_traffic(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(OrderFlow.traffic_source)
    await call.message.answer(
        "Укажите, для какого <b>источника трафика</b> нужен креатив\n"
        "(Telegram, Facebook, Google или другой):",
        reply_markup=nav_kb("back:country_language"),
    )
    await call.answer()


@router.message(OrderFlow.traffic_source)
async def msg_traffic_source(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if not text:
        await message.answer("Введите источник трафика текстом.")
        return
    await state.update_data(traffic_source=text)
    await state.set_state(OrderFlow.quantity)
    await message.answer(
        "Сколько <b>креативов</b> вам необходимо? (введите целое число):",
        reply_markup=nav_kb("back:traffic_source"),
    )


@router.callback_query(F.data == "back:quantity")
async def cb_back_quantity(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(OrderFlow.quantity)
    await call.message.answer(
        "Сколько <b>креативов</b> вам необходимо? (введите целое число):",
        reply_markup=nav_kb("back:traffic_source"),
    )
    await call.answer()


@router.message(OrderFlow.quantity)
async def msg_quantity(message: Message, state: FSMContext, catalog: Catalog) -> None:
    raw = (message.text or "").strip()
    try:
        qty = int(raw)
    except ValueError:
        await message.answer("Введите целое число (например, <code>1</code> или <code>5</code>).")
        return
    if qty < 1 or qty > 200:
        await message.answer("Укажите количество от 1 до 200.")
        return
    data = await state.get_data()
    total_amount = catalog.calculate_total(data["vertical_id"], data["format_id"], qty)
    await state.update_data(quantity=qty, total_amount=total_amount)
    await state.set_state(OrderFlow.creative_size)
    await message.answer(
        "Укажите необходимый <b>размер креатива</b> (например: <code>1080x1080</code>, <code>9:16</code>):",
        reply_markup=nav_kb("back:quantity"),
    )


@router.callback_query(F.data == "back:creative_size")
async def cb_back_size(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(OrderFlow.creative_size)
    await call.message.answer(
        "Укажите необходимый <b>размер креатива</b> (например: <code>1080x1080</code>, <code>9:16</code>):",
        reply_markup=nav_kb("back:quantity"),
    )
    await call.answer()


@router.message(OrderFlow.creative_size)
async def msg_creative_size(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if not text:
        await message.answer("Введите размер креатива текстом.")
        return
    await state.update_data(creative_size=text)
    await state.set_state(OrderFlow.ad_text)
    await message.answer(
        "Напишите <b>текст для креатива</b> (заголовок, оффер, CTA):",
        reply_markup=nav_kb("back:creative_size"),
    )


@router.callback_query(F.data == "back:ad_text")
async def cb_back_ad_text(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(OrderFlow.ad_text)
    await call.message.answer(
        "Напишите <b>текст для креатива</b> (заголовок, оффер, CTA):",
        reply_markup=nav_kb("back:creative_size"),
    )
    await call.answer()


@router.message(OrderFlow.ad_text)
async def msg_ad_text(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if not text:
        await message.answer("Введите текст для креатива.")
        return
    await state.update_data(ad_text=text, examples=[])
    await state.set_state(OrderFlow.examples)
    await message.answer(
        "Прикрепите <b>примеры желаемых креативов</b> (фото, видео или документ).\n"
        "Когда загрузите всё — нажмите <b>«Готово»</b> (или «Пропустить»).",
        reply_markup=examples_kb(0),
    )


@router.callback_query(F.data == "back:examples")
async def cb_back_examples(call: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    count = len(data.get("examples", []))
    await state.set_state(OrderFlow.examples)
    await call.message.answer(
        "Прикрепите <b>примеры желаемых креативов</b> (фото, видео или документ) "
        "и нажмите <b>«Готово»</b>.",
        reply_markup=examples_kb(count),
    )
    await call.answer()


@router.message(OrderFlow.examples, F.photo | F.video | F.document)
async def msg_example_file(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    examples: list[dict[str, str]] = list(data.get("examples", []))
    if message.photo:
        examples.append({"type": "photo", "file_id": message.photo[-1].file_id})
    elif message.video:
        examples.append({"type": "video", "file_id": message.video.file_id})
    elif message.document:
        examples.append({"type": "document", "file_id": message.document.file_id})
    await state.update_data(examples=examples)
    await message.answer(
        f"Файл добавлен (всего: {len(examples)}). Отправьте ещё или нажмите <b>«Готово»</b>.",
        reply_markup=examples_kb(len(examples)),
    )


@router.callback_query(OrderFlow.examples, F.data == "examples:done")
async def cb_examples_done(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(OrderFlow.comments)
    await call.message.answer(
        "Есть ли у вас <b>пожелания к заказу</b>? (ключевые слова, цветовая гамма и т. п.)\n"
        "Если пожеланий нет — нажмите «Нет / Пропустить».",
        reply_markup=nav_kb("back:examples", skip_callback="comments:skip", skip_label="⏭ Нет / Пропустить"),
    )
    await call.answer()


@router.callback_query(F.data == "back:comments")
async def cb_back_comments(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(OrderFlow.comments)
    await call.message.answer(
        "Есть ли у вас <b>пожелания к заказу</b>? (ключевые слова, цветовая гамма и т. п.)\n"
        "Если пожеланий нет — нажмите «Нет / Пропустить».",
        reply_markup=nav_kb("back:examples", skip_callback="comments:skip", skip_label="⏭ Нет / Пропустить"),
    )
    await call.answer()


@router.callback_query(OrderFlow.comments, F.data == "comments:skip")
async def cb_comments_skip(call: CallbackQuery, state: FSMContext, catalog: Catalog) -> None:
    await state.update_data(comments="нет")
    data = await state.get_data()
    await state.set_state(OrderFlow.confirm)
    await call.message.answer(_render_summary(data, catalog), reply_markup=confirm_kb())
    await call.answer()


@router.message(OrderFlow.comments)
async def msg_comments(message: Message, state: FSMContext, catalog: Catalog) -> None:
    text = (message.text or "").strip() or "нет"
    await state.update_data(comments=text)
    data = await state.get_data()
    await state.set_state(OrderFlow.confirm)
    await message.answer(_render_summary(data, catalog), reply_markup=confirm_kb())


# ---------------------------------------------------------------------------
# Confirmation & Payment
# ---------------------------------------------------------------------------

@router.callback_query(OrderFlow.confirm, F.data == "confirm:submit")
async def cb_confirm_submit(
    call: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    db: BotDatabase,
    settings: Settings,
    catalog: Catalog,
) -> None:
    data = await state.get_data()
    user = call.from_user
    db.upsert_user(user.id, user.username, user.full_name)

    order = db.create_order(
        user_id=user.id,
        vertical_id=data["vertical_id"],
        vertical_label=data["vertical_label"],
        format_id=data["format_id"],
        format_label=data["format_label"],
        country_language=data["country_language"],
        traffic_source=data["traffic_source"],
        quantity=int(data["quantity"]),
        creative_size=data["creative_size"],
        ad_text=data["ad_text"],
        examples=list(data.get("examples", [])),
        comments=data.get("comments", ""),
        unit_price=float(data["unit_price"]),
        total_amount=float(data["total_amount"]),
        currency=catalog.currency,
    )
    await state.clear()

    payload = {
        "order_id": order["id"],
        "user_id": user.id,
        "username": user.username or "",
        "vertical": order["vertical_label"],
        "format": order["format_label"],
        "quantity": order["quantity"],
        "amount": order["total_amount"],
        "currency": order["currency"],
    }
    payment_url = await request_payment_url(settings.make_webhook_url, payload)
    if payment_url:
        order = db.set_order_payment_url(order["id"], payment_url)

    balance = db.get_balance(user.id)
    balance_enough = balance >= float(order["total_amount"])

    user_label = _format_user_label(user.username, user.full_name)
    await _send_order_to_manager(bot, settings, catalog, order, user_label, "Новый заказ")

    msg = (
        f"<b>🎉 Заказ #{order['id']} принят!</b>\n\n"
        f"Сумма к оплате: <b>{catalog.format_price(order['total_amount'])}</b>\n"
        f"Ваш баланс: <b>{catalog.format_price(balance)}</b>\n"
    )
    if payment_url:
        msg += f"\nСсылка для оплаты: {html.escape(payment_url)}"
    await call.message.answer(
        msg,
        reply_markup=payment_choice_kb(order["id"], balance_enough, payment_url, has_wallets=bool(settings.wallets)),
    )
    await call.answer()


@router.callback_query(F.data.startswith("pay:crypto:"))
async def cb_pay_crypto_menu(call: CallbackQuery, settings: Settings, db: BotDatabase, catalog: Catalog) -> None:
    order_id = int(call.data.split(":")[2])
    order = db.get_order(order_id)
    if not order or order["user_id"] != call.from_user.id:
        await call.answer("Заказ не найден", show_alert=True)
        return
    if not settings.wallets:
        await call.answer("Кошельки пока не настроены", show_alert=True)
        return
    await call.message.answer(
        f"Выберите сеть для оплаты заказа <b>#{order_id}</b> "
        f"(сумма: <b>{catalog.format_price(order['total_amount'])}</b>):",
        reply_markup=wallets_kb(settings, f"wpay:{order_id}"),
    )
    await call.answer()


def _find_wallet(settings: Settings, wallet_id: str) -> dict[str, str] | None:
    for wallet in settings.wallets:
        if wallet["id"] == wallet_id:
            return wallet
    return None


@router.callback_query(F.data.startswith("wpay:"))
async def cb_wallet_for_order(call: CallbackQuery, settings: Settings, db: BotDatabase, catalog: Catalog) -> None:
    _, raw_order_id, wallet_id = call.data.split(":", 2)
    order_id = int(raw_order_id)
    order = db.get_order(order_id)
    wallet = _find_wallet(settings, wallet_id)
    if not order or order["user_id"] != call.from_user.id or not wallet:
        await call.answer("Данные оплаты не найдены", show_alert=True)
        return

    amount_str = catalog.format_price(order["total_amount"])
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Я оплатил", callback_data=f"cpaid:order:{order_id}:{wallet_id}")],
            [InlineKeyboardButton(text="⬅️ Другая сеть", callback_data=f"pay:crypto:{order_id}")],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="menu:home")],
        ]
    )
    await call.message.answer(
        f"<b>Оплата заказа #{order_id}</b>\n\n"
        f"Сумма: <b>{amount_str}</b>\n"
        f"Сеть: <b>{html.escape(wallet['label'])}</b>\n"
        f"Адрес (нажмите, чтобы скопировать):\n<code>{html.escape(wallet['address'])}</code>\n\n"
        "⚠️ Проверьте сеть перед отправкой перевода.\n"
        "После оплаты нажмите <b>«✅ Я оплатил»</b> и пришлите скриншот или TxID.",
        reply_markup=kb,
    )
    await call.answer()


@router.callback_query(F.data.startswith("wtop:"))
async def cb_wallet_for_topup(call: CallbackQuery, settings: Settings, catalog: Catalog) -> None:
    _, raw_amount, wallet_id = call.data.split(":", 2)
    amount = round(float(raw_amount), 2)
    wallet = _find_wallet(settings, wallet_id)
    if not wallet:
        await call.answer("Кошелёк не найден", show_alert=True)
        return

    amount_str = catalog.format_price(amount)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Я оплатил", callback_data=f"cpaid:topup:{amount:.2f}:{wallet_id}")],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="menu:home")],
        ]
    )
    await call.message.answer(
        f"<b>Пополнение баланса</b>\n\n"
        f"Сумма: <b>{amount_str}</b>\n"
        f"Сеть: <b>{html.escape(wallet['label'])}</b>\n"
        f"Адрес (нажмите, чтобы скопировать):\n<code>{html.escape(wallet['address'])}</code>\n\n"
        "⚠️ Проверьте сеть перед отправкой перевода.\n"
        "После оплаты нажмите <b>«✅ Я оплатил»</b> и пришлите скриншот или TxID.",
        reply_markup=kb,
    )
    await call.answer()


@router.callback_query(F.data.startswith("cpaid:"))
async def cb_crypto_paid_prompt(call: CallbackQuery, state: FSMContext) -> None:
    _, kind, ref, wallet_id = call.data.split(":", 3)
    await state.set_state(CryptoProofFlow.proof)
    await state.update_data(proof_kind=kind, proof_ref=ref, proof_wallet_id=wallet_id)
    await call.message.answer(
        "Пришлите <b>скриншот перевода</b> или <b>TxID / хэш транзакции</b>.\n"
        "Менеджер проверит оплату и подтвердит её.",
        reply_markup=nav_kb("menu:home", skip_callback="cpaid:skip", skip_label="⏭ Отправить без скриншота"),
    )
    await call.answer()


async def _forward_crypto_proof(
    bot: Bot,
    settings: Settings,
    catalog: Catalog,
    user_id: int,
    user_label: str,
    kind: str,
    ref: str,
    wallet_id: str,
    proof_text: str,
    photo_file_id: str | None = None,
) -> None:
    if not settings.manager_chat_id:
        return
    wallet = _find_wallet(settings, wallet_id)
    wallet_label = wallet["label"] if wallet else wallet_id
    if kind == "order":
        title = f"Крипто-оплата заказа #{ref}"
        approve_cb = f"mgr:ok_order:{ref}"
        reject_cb = f"mgr:no_order:{ref}"
    else:
        title = f"Пополнение баланса на {catalog.format_price(float(ref))}"
        approve_cb = f"mgr:ok_topup:{user_id}:{ref}"
        reject_cb = f"mgr:no_topup:{user_id}:{ref}"

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Подтвердить", callback_data=approve_cb),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=reject_cb),
            ]
        ]
    )
    caption = (
        f"<b>{html.escape(title)}</b>\n"
        f"Клиент: {html.escape(user_label)} (ID: <code>{user_id}</code>)\n"
        f"Сеть: <b>{html.escape(wallet_label)}</b>\n"
        f"Комментарий / TxID: {html.escape(proof_text or 'не указан')}"
    )
    try:
        if photo_file_id:
            await bot.send_photo(settings.manager_chat_id, photo_file_id, caption=caption, reply_markup=kb)
        else:
            await bot.send_message(settings.manager_chat_id, caption, reply_markup=kb)
    except Exception as exc:
        logger.warning("Failed to send crypto proof to manager: %s", exc)


@router.callback_query(CryptoProofFlow.proof, F.data == "cpaid:skip")
async def cb_crypto_proof_skip(
    call: CallbackQuery,
    state: FSMContext,
    bot: Bot,
    settings: Settings,
    catalog: Catalog,
) -> None:
    data = await state.get_data()
    await state.clear()
    user_label = _format_user_label(call.from_user.username, call.from_user.full_name)
    await _forward_crypto_proof(
        bot, settings, catalog,
        call.from_user.id, user_label,
        data["proof_kind"], data["proof_ref"], data["proof_wallet_id"],
        "без скриншота",
    )
    await call.message.answer(
        "Спасибо! Уведомление об оплате передано менеджеру. Мы скоро подтвердим перевод.",
        reply_markup=main_menu_kb(),
    )
    await call.answer()


@router.message(CryptoProofFlow.proof)
async def msg_crypto_proof(
    message: Message,
    state: FSMContext,
    bot: Bot,
    settings: Settings,
    catalog: Catalog,
) -> None:
    data = await state.get_data()
    await state.clear()
    user = message.from_user
    user_label = _format_user_label(user.username if user else None, user.full_name if user else None)
    photo_id = message.photo[-1].file_id if message.photo else None
    proof_text = message.caption or message.text or ("скриншот" if photo_id else "")
    await _forward_crypto_proof(
        bot, settings, catalog,
        user.id if user else 0, user_label,
        data["proof_kind"], data["proof_ref"], data["proof_wallet_id"],
        proof_text, photo_id,
    )
    await message.answer(
        "Спасибо! Подтверждение оплаты передано менеджеру. Как только перевод проверится — мы вас уведомим.",
        reply_markup=main_menu_kb(),
    )


@router.callback_query(F.data.startswith("mgr:"))
async def cb_manager_crypto_action(
    call: CallbackQuery,
    bot: Bot,
    db: BotDatabase,
    settings: Settings,
    catalog: Catalog,
) -> None:
    if not settings.manager_chat_id or call.from_user.id != settings.manager_chat_id:
        await call.answer("Недостаточно прав", show_alert=True)
        return
    parts = call.data.split(":")
    action = parts[1]
    if action == "ok_order":
        order_id = int(parts[2])
        order = db.update_order_status(order_id, "paid")
        if order:
            await bot.send_message(order["user_id"], f"✅ Оплата заказа <b>#{order_id}</b> подтверждена! Запустили выполнение.")
            asyncio.create_task(_run_auto_fulfillment(bot, db, settings, order))
        await call.answer("Заказ отмечен оплаченным")
    elif action == "deliver":
        order_id = int(parts[2])
        order = db.get_order(order_id)
        order_dir = settings.db_path.parent / "generated" / f"order_{order_id}"
        files = sorted(order_dir.glob("*.png")) if order_dir.exists() else []
        if not order or not files:
            await call.answer("Файлы не найдены", show_alert=True)
            return
        for idx, path in enumerate(files, start=1):
            await bot.send_document(
                order["user_id"],
                FSInputFile(path),
                caption=f"🎨 Готовый креатив #{idx} к заказу #{order_id}",
            )
        db.update_order_status(order_id, "completed")
        await call.message.answer(f"✅ Отправил {len(files)} файл(ов) клиенту по заказу <b>#{order_id}</b>.")
        await call.answer("Отправлено клиенту")
    elif action == "regen":
        order_id = int(parts[2])
        order = db.get_order(order_id)
        if not order:
            await call.answer("Заказ не найден", show_alert=True)
            return
        await call.answer("Запускаю перегенерацию...")
        asyncio.create_task(_run_auto_fulfillment(bot, db, settings, order))
    elif action == "no_order":
        order_id = int(parts[2])
        order = db.get_order(order_id)
        if order:
            await bot.send_message(order["user_id"], f"❌ Оплата заказа <b>#{order_id}</b> не найдена. Свяжитесь с {settings.manager_username}.")
        await call.answer("Оплата отклонена")
    elif action == "ok_topup":
        target_user_id = int(parts[2])
        amount = round(float(parts[3]), 2)
        new_bal = db.credit_balance(target_user_id, amount, "Крипто-пополнение баланса")
        await bot.send_message(
            target_user_id,
            f"✅ Баланс пополнен на <b>{catalog.format_price(amount)}</b>! "
            f"Текущий баланс: <b>{catalog.format_price(new_bal)}</b>.",
        )
        await call.answer("Баланс пополнен")
    elif action == "no_topup":
        target_user_id = int(parts[2])
        amount = round(float(parts[3]), 2)
        await bot.send_message(
            target_user_id,
            f"❌ Пополнение на <b>{catalog.format_price(amount)}</b> не подтверждено. Свяжитесь с {settings.manager_username}.",
        )
        await call.answer("Пополнение отклонено")


@router.callback_query(F.data.startswith("pay:balance:"))
async def cb_pay_balance(
    call: CallbackQuery,
    bot: Bot,
    db: BotDatabase,
    settings: Settings,
    catalog: Catalog,
) -> None:
    order_id = int(call.data.split(":")[2])
    ok, order, new_balance = db.pay_order_from_balance(order_id, call.from_user.id)
    if not order:
        await call.answer("Заказ не найден", show_alert=True)
        return
    if not ok:
        await call.answer(
            f"Недостаточно средств. Баланс: {catalog.format_price(new_balance)}",
            show_alert=True,
        )
        return

    user_label = _format_user_label(call.from_user.username, call.from_user.full_name)
    await _send_order_to_manager(bot, settings, catalog, order, user_label, "Заказ оплачен с баланса")
    await call.message.answer(
        f"<b>✅ Заказ #{order_id} оплачен с баланса!</b>\n"
        f"Остаток баланса: <b>{catalog.format_price(new_balance)}</b>\n"
        "Мы уже запустили выполнение заказа.",
        reply_markup=main_menu_kb(),
    )
    await call.answer()
    asyncio.create_task(_run_auto_fulfillment(bot, db, settings, order))


@router.callback_query(F.data.startswith("pay:link:"))
async def cb_pay_link(
    call: CallbackQuery,
    db: BotDatabase,
    settings: Settings,
    catalog: Catalog,
) -> None:
    order_id = int(call.data.split(":")[2])
    order = db.get_order(order_id)
    if not order or order["user_id"] != call.from_user.id:
        await call.answer("Заказ не найден", show_alert=True)
        return
    if order.get("payment_url"):
        await call.message.answer(
            f"Ссылка на оплату заказа #{order_id}:\n{html.escape(order['payment_url'])}",
            reply_markup=main_menu_kb(),
        )
        await call.answer()
        return

    payload = {
        "order_id": order["id"],
        "user_id": order["user_id"],
        "vertical": order["vertical_label"],
        "format": order["format_label"],
        "quantity": order["quantity"],
        "amount": order["total_amount"],
        "currency": order["currency"],
    }
    payment_url = await request_payment_url(settings.make_webhook_url, payload)
    if payment_url:
        db.set_order_payment_url(order["id"], payment_url)
        await call.message.answer(
            f"Ссылка на оплату заказа #{order_id}:\n{html.escape(payment_url)}",
            reply_markup=main_menu_kb(),
        )
    else:
        await call.message.answer(
            f"Онлайн-оплата пока не подключена. Напишите менеджеру ({html.escape(settings.manager_username)}) "
            f"и назовите номер заказа <b>#{order_id}</b> "
            f"(сумма: <b>{catalog.format_price(order['total_amount'])}</b>).",
            reply_markup=main_menu_kb(),
        )
    await call.answer()


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

def create_dispatcher(settings: Settings) -> tuple[Dispatcher, BotDatabase, Catalog]:
    db = BotDatabase(settings.db_path)
    catalog = Catalog.from_file(settings.catalog_path)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    dp["db"] = db
    dp["catalog"] = catalog
    dp["settings"] = settings
    return dp, db, catalog


async def run_bot() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    settings = load_settings()
    if not settings.bot_token:
        raise RuntimeError(
            "BOT_TOKEN is not set. Copy .env.example to .env and paste your token from @BotFather."
        )

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp, _, _ = create_dispatcher(settings)
    logger.info("Starting creative order bot...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(run_bot())
