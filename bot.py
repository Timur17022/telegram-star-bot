import asyncio
import re
from dataclasses import dataclass
from datetime import datetime, timezone

import aiosqlite
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup


# =========================
# НАСТРОЙКИ (поменяй тут)
# =========================
BOT_TOKEN = "PASTE_YOUR_TOKEN_HERE"   # токен от @BotFather
ADMIN_ID = 0                          # <-- сюда ВСТАВЬ свой числовой ID (из @userinfobot)

RATE = 1.5  # 1 ⭐ = 1.5 ₽
CURRENCY = "₽"
PRODUCT_NAME = "звёзды"

ADMIN_CONTACT_USERNAME = "@Minions_Love143"
CARD_REQUISITES = "2200150262028290"


# =========================
# FSM состояния
# =========================
class BuyFlow(StatesGroup):
    waiting_stars = State()
    waiting_comment = State()


# =========================
# База данных
# =========================
DB_PATH = "orders.db"

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    username TEXT,
    full_name TEXT,
    stars INTEGER NOT NULL,
    amount REAL NOT NULL,
    status TEXT NOT NULL,
    comment TEXT,
    created_at TEXT NOT NULL
);
"""

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(CREATE_TABLE_SQL)
        await db.commit()

async def create_order(user_id: int, username: str, full_name: str, stars: int, amount: float, comment: str) -> int:
    created_at = datetime.now(timezone.utc).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO orders (user_id, username, full_name, stars, amount, status, comment, created_at)
            VALUES (?, ?, ?, ?, ?, 'PAID', ?, ?)
            """,
            (user_id, username, full_name, stars, amount, comment, created_at),
        )
        await db.commit()
        return cur.lastrowid

async def update_order_status(order_id: int, status: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
        await db.commit()

async def get_order(order_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT id, user_id, username, full_name, stars, amount, status, comment, created_at FROM orders WHERE id = ?",
            (order_id,)
        )
        return await cur.fetchone()


# =========================
# Утилиты
# =========================
def format_rub(amount: float) -> str:
    return f"{amount:.2f} {CURRENCY}"

def calc_amount(stars: int) -> float:
    return stars * RATE

def is_valid_stars(text: str) -> bool:
    if not text:
        return False
    if not re.fullmatch(r"\d+", text.strip()):
        return False
    n = int(text.strip())
    return 1 <= n <= 1_000_000

def main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Купить звёзды", callback_data="buy")],
        [InlineKeyboardButton(text="🧮 Калькулятор", callback_data="calc")],
        [InlineKeyboardButton(text="ℹ️ Информация", callback_data="info")],
    ])

def back_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")]
    ])

def after_calc_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Купить", callback_data="buy")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")]
    ])

def payment_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Я оплатил", callback_data="i_paid")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="buy")]
    ])

def order_admin_kb(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"admin_confirm:{order_id}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"admin_reject:{order_id}"),
        ]
    ])

def change_or_cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Изменить количество", callback_data="buy")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")]
    ])


# =========================
# Бот
# =========================
@dataclass
class DraftOrder:
    stars: int
    amount: float


dp = Dispatcher()

@dp.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    text = (
        f"👋 Привет! Я бот для покупки {PRODUCT_NAME}.\n\n"
        f"💱 Курс: 1 ⭐ = {RATE} {CURRENCY}\n"
        f"Выберите действие:"
    )
    await message.answer(text, reply_markup=main_menu_kb())


@dp.callback_query(F.data == "menu")
async def cb_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(
        f"Главное меню.\n\n💱 Курс: 1 ⭐ = {RATE} {CURRENCY}",
        reply_markup=main_menu_kb()
    )
    await call.answer()


@dp.callback_query(F.data == "info")
async def cb_info(call: CallbackQuery):
    text = (
        f"ℹ️ Информация\n\n"
        f"• Товар: {PRODUCT_NAME}\n"
        f"• Курс: 1 ⭐ = {RATE} {CURRENCY}\n"
        f"• Оплата: перевод по карте\n\n"
        f"Контакт: {ADMIN_CONTACT_USERNAME}"
    )
    await call.message.edit_text(text, reply_markup=back_menu_kb())
    await call.answer()


@dp.callback_query(F.data.in_({"buy", "calc"}))
async def cb_buy_or_calc(call: CallbackQuery, state: FSMContext):
    await state.clear()
    mode = call.data

    text = (
        "Введите количество звёзд (целое число, минимум 1).\n\n"
        "Пример: 100"
    )
    await state.set_state(BuyFlow.waiting_stars)
    await state.update_data(mode=mode)
    await call.message.edit_text(text, reply_markup=back_menu_kb())
    await call.answer()


@dp.message(BuyFlow.waiting_stars)
async def on_stars_input(message: Message, state: FSMContext):
    data = await state.get_data()
    mode = data.get("mode", "buy")

    raw = (message.text or "").strip()
    if not is_valid_stars(raw):
        await message.answer("❗ Введите целое число (минимум 1). Например: 100")
        return

    stars = int(raw)
    amount = calc_amount(stars)
    await state.update_data(draft=DraftOrder(stars=stars, amount=amount).__dict__)

    if mode == "calc":
        text = (
            f"🧮 Расчёт:\n"
            f"Количество: {stars} ⭐\n"
            f"Сумма: {format_rub(amount)}\n\n"
            f"Хотите оформить покупку?"
        )
        await state.clear()
        await message.answer(text, reply_markup=after_calc_kb())
        return

    # buy mode
    text = (
        f"✅ Заказ почти готов:\n"
        f"Количество: {stars} ⭐\n"
        f"Сумма к оплате: {format_rub(amount)}\n\n"
        f"Нажмите «Оплатить», чтобы получить реквизиты."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Оплатить", callback_data="pay")],
        [InlineKeyboardButton(text="✏️ Изменить количество", callback_data="buy")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")],
    ])
    await message.answer(text, reply_markup=kb)


@dp.callback_query(F.data == "pay")
async def cb_pay(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    draft = data.get("draft")
    if not draft:
        await call.message.edit_text("Сначала укажите количество звёзд.", reply_markup=main_menu_kb())
        await call.answer()
        return

    stars = int(draft["stars"])
    amount = float(draft["amount"])

    text = (
        f"💳 Оплата\n\n"
        f"Переведите: {format_rub(amount)}\n"
        f"На карту: `{CARD_REQUISITES}`\n\n"
        f"После оплаты нажмите «✅ Я оплатил».\n"
        f"Если хотите, можете добавить комментарий (время перевода/последние 4 цифры карты) — бот попросит его на следующем шаге."
    )
    await call.message.edit_text(text, reply_markup=payment_kb(), parse_mode="Markdown")
    await call.answer()


@dp.callback_query(F.data == "i_paid")
async def cb_i_paid(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    draft = data.get("draft")
    if not draft:
        await call.message.edit_text("Сначала укажите количество звёзд.", reply_markup=main_menu_kb())
        await call.answer()
        return

    await state.set_state(BuyFlow.waiting_comment)

    text = (
        "✍️ Напишите комментарий к оплате (необязательно).\n"
        "Например: «Перевёл в 18:42, последние 4 цифры 1234»\n\n"
        "Если комментарий не нужен — отправьте «-»"
    )
    await call.message.edit_text(text, reply_markup=back_menu_kb())
    await call.answer()


@dp.message(BuyFlow.waiting_comment)
async def on_comment(message: Message, bot: Bot, state: FSMContext):
    data = await state.get_data()
    draft = data.get("draft")
    if not draft:
        await state.clear()
        await message.answer("Сессия сброшена. Нажмите /start")
        return

    stars = int(draft["stars"])
    amount = float(draft["amount"])

    comment = (message.text or "").strip()
    if comment == "-":
        comment = ""

    user = message.from_user
    username = f"@{user.username}" if user.username else ""
    full_name = (user.full_name or "").strip()

    # создаём заявку
    order_id = await create_order(
        user_id=user.id,
        username=username,
        full_name=full_name,
        stars=stars,
        amount=amount,
        comment=comment
    )

    await state.clear()

    # пользователю
    await message.answer(
        "✅ Спасибо! Заявка отправлена админу.\n"
        "Ожидайте подтверждения.",
        reply_markup=change_or_cancel_kb()
    )

    # админу
    if ADMIN_ID and ADMIN_ID != 0:
        created_at_local = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        admin_text = (
            f"🧾 Новая заявка (оплатил)\n\n"
            f"ID: #{order_id}\n"
            f"Пользователь: {full_name} {username}\n"
            f"user_id: {user.id}\n"
            f"Количество: {stars} ⭐\n"
            f"Сумма: {format_rub(amount)}\n"
            f"Карта: {CARD_REQUISITES}\n"
            f"Время: {created_at_local}\n"
        )
        if comment:
            admin_text += f"\nКомментарий: {comment}"

        await bot.send_message(
            chat_id=ADMIN_ID,
            text=admin_text,
            reply_markup=order_admin_kb(order_id)
        )
    else:
        # если админ ID не настроен
        await message.answer(
            "⚠️ Внимание: ADMIN_ID не настроен, поэтому уведомление админу не отправлено.\n"
            "Укажи ADMIN_ID в коде (получить можно у @userinfobot)."
        )


@dp.callback_query(F.data.startswith("admin_confirm:"))
async def admin_confirm(call: CallbackQuery, bot: Bot):
    if call.from_user.id != ADMIN_ID:
        await call.answer("Нет доступа", show_alert=True)
        return

    order_id = int(call.data.split(":")[1])
    order = await get_order(order_id)
    if not order:
        await call.answer("Заявка не найдена", show_alert=True)
        return

    _, user_id, username, full_name, stars, amount, status, comment, created_at = order
    await update_order_status(order_id, "CONFIRMED")

    await call.message.edit_text(
        call.message.text + "\n\n✅ Статус: ПОДТВЕРЖДЕНО",
    )
    await call.answer("Подтверждено")

    await bot.send_message(
        chat_id=user_id,
        text=(
            f"✅ Оплата подтверждена!\n"
            f"Ваш заказ: {stars} ⭐ на сумму {format_rub(amount)}.\n"
            f"Если нужно — напишите: {ADMIN_CONTACT_USERNAME}"
        )
    )


@dp.callback_query(F.data.startswith("admin_reject:"))
async def admin_reject(call: CallbackQuery, bot: Bot):
    if call.from_user.id != ADMIN_ID:
        await call.answer("Нет доступа", show_alert=True)
        return

    order_id = int(call.data.split(":")[1])
    order = await get_order(order_id)
    if not order:
        await call.answer("Заявка не найдена", show_alert=True)
        return

    _, user_id, username, full_name, stars, amount, status, comment, created_at = order
    await update_order_status(order_id, "REJECTED")

    await call.message.edit_text(
        call.message.text + "\n\n❌ Статус: ОТКЛОНЕНО",
    )
    await call.answer("Отклонено")

    await bot.send_message(
        chat_id=user_id,
        text=(
            "❌ Не удалось подтвердить оплату.\n"
            "Пожалуйста, проверьте перевод и напишите админу:\n"
            f"{ADMIN_CONTACT_USERNAME}"
        )
    )


async def main():
    await init_db()
    bot = Bot(token=BOT_TOKEN)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())