import os
import asyncio
import logging
import sqlite3
from dotenv import load_dotenv  # Импортируем загрузчик .env
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.exceptions import TelegramAPIError

# 1. Читаем переменные из файла .env
load_dotenv()

# 2. Достаем значения безопасным путем
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID"))

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# ==========================================
# 1. СОСТОЯНИЯ (FSM)
# ==========================================
class ProfileForm(StatesGroup):
    name = State()   # Шаг 1: Имя
    age = State()    # Шаг 2: Возраст
    about = State()  # Шаг 3: О себе

class AdminBroadcast(StatesGroup):
    message = State() # Шаг для ввода текста рассылки

# ==========================================
# 2. РАБОТА С БАЗОЙ ДАННЫХ (SQLite)
# ==========================================
DB_NAME = "bot_database.db"

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            first_name TEXT,
            username TEXT
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS profiles (
            user_id INTEGER PRIMARY KEY,
            name TEXT,
            age INTEGER,
            about TEXT
        )
    ''')
    conn.commit()
    conn.close()

def register_user(user_id: int, first_name: str, username: str):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT OR IGNORE INTO users (user_id, first_name, username) VALUES (?, ?, ?)",
        (user_id, first_name, username)
    )
    conn.commit()
    conn.close()

def save_profile(user_id: int, data: dict):
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO profiles (user_id, name, age, about)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            name=excluded.name,
            age=excluded.age,
            about=excluded.about
    ''', (user_id, data["name"], int(data["age"]), data["about"]))
    conn.commit()
    conn.close()

def get_all_user_ids() -> list:
    """Возвращает список всех ID пользователей из базы."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT user_id FROM users")
    rows = cursor.fetchall()
    conn.close()
    return [row[0] for row in rows]

def get_all_profiles() -> list:
    """Возвращает список всех заполненных анкет."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT user_id, name, age, about FROM profiles")
    rows = cursor.fetchall()
    conn.close()
    return rows

# ==========================================
# 3. КЛАВИАТУРЫ
# ==========================================
main_keyboard = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="📝 Заполнить анкету")],
        [KeyboardButton(text="📊 Статистика бота")]
    ],
    resize_keyboard=True
)

admin_inline_kb = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="📢 Сделать рассылку", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text="📋 Посмотреть все анкеты", callback_data="admin_view_profiles")]
    ]
)

# ==========================================
# 4. ОБРАБОТЧИКИ ОБЫЧНЫХ ПОЛЬЗОВАТЕЛЕЙ
# ==========================================

@dp.message(CommandStart())
async def handle_start(message: types.Message):
    register_user(
        user_id=message.from_user.id,
        first_name=message.from_user.first_name or "Пользователь",
        username=message.from_user.username or "нет_юзернейма"
    )
    await message.answer(
        f"Привет, {message.from_user.first_name}! 👋\nВыбери действие в меню ниже:",
        reply_markup=main_keyboard
    )

@dp.message(F.text == "📊 Статистика бота")
async def show_stats(message: types.Message):
    total = len(get_all_user_ids())
    await message.answer(f"📈 Всего пользователей в базе: **{total}**", parse_mode="Markdown")

# --- Логика анкеты (FSM) ---
@dp.message(F.text == "📝 Заполнить анкету")
@dp.message(Command("form"))
async def start_form(message: types.Message, state: FSMContext):
    await state.set_state(ProfileForm.name)
    await message.answer("Как тебя зовут?")

@dp.message(ProfileForm.name)
async def process_name(message: types.Message, state: FSMContext):
    await state.update_data(name=message.text)
    await state.set_state(ProfileForm.age)
    await message.answer(f"Приятно познакомиться, {message.text}! Сколько тебе лет?")

@dp.message(ProfileForm.age)
async def process_age(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Пожалуйста, введи возраст цифрами!")
        return
    await state.update_data(age=message.text)
    await state.set_state(ProfileForm.about)
    await message.answer("Расскажи немного о себе:")

@dp.message(ProfileForm.about)
async def process_about(message: types.Message, state: FSMContext):
    await state.update_data(about=message.text)
    user_data = await state.get_data()
    save_profile(message.from_user.id, user_data)
    await state.clear()
    await message.answer("🎉 Твоя анкета успешно сохранена!", reply_markup=main_keyboard)

# ==========================================
# 5. АДМИН-ПАНЕЛЬ
# ==========================================

# Вход в админ-панель по команде /admin
@dp.message(Command("admin"))
async def admin_panel(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("⛔ У вас нет прав администратора.")
        return

    await message.answer("👑 **Панель администратора**", reply_markup=admin_inline_kb, parse_mode="Markdown")

# Просмотр всех анкет
@dp.callback_query(F.data == "admin_view_profiles")
async def view_profiles_handler(callback: types.CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        return

    profiles = get_all_profiles()
    if not profiles:
        await callback.message.answer("📭 В базе пока нет ни одной анкеты.")
        await callback.answer()
        return

    text = "📋 **Список всех анкет:**\n\n"
    for user_id, name, age, about in profiles:
        text += f"👤 ID: `{user_id}` | **{name}**, {age} лет\n💬 _{about}_\n───\n"

    await callback.message.answer(text, parse_mode="Markdown")
    await callback.answer()

# Начало процесса рассылки
@dp.callback_query(F.data == "admin_broadcast")
async def start_broadcast(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        return

    await state.set_state(AdminBroadcast.message)
    await callback.message.answer("✏️ Введите текст сообщения для рассылки всем пользователям:")
    await callback.answer()

# Отправка рассылки пользователям
@dp.message(AdminBroadcast.message)
async def send_broadcast(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return

    broadcast_text = message.text
    user_ids = get_all_user_ids()
    
    await message.answer(f"⏳ Начинаю рассылку на {len(user_ids)} пользователей...")
    
    successful = 0
    failed = 0

    for uid in user_ids:
        try:
            await bot.send_message(chat_id=uid, text=broadcast_text)
            successful += 1
            await asyncio.sleep(0.05)  # Небольшая пауза, чтобы не превысить лимиты Telegram
        except TelegramAPIError:
            # Если пользователь заблокировал бота или удалил аккаунт
            failed += 1

    await state.clear()
    await message.answer(
        f"✅ **Рассылка завершена!**\n\n"
        f"👍 Доставлено: **{successful}**\n"
        f"🚫 Ошибок (бот заблокирован): **{failed}**",
        parse_mode="Markdown"
    )

# ==========================================
# 6. ЗАПУСК
# ==========================================
async def main():
    logging.basicConfig(level=logging.INFO)
    init_db()
    print("Бот и БД запущены!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())