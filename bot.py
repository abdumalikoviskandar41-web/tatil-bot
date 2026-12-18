import asyncio
import calendar
import os
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup

# --- SOZLAMALAR (Railway Variables) ---
TOKEN = os.environ["BOT_TOKEN"]
GROUP_ID = int(os.environ["GROUP_ID"])

TZ = ZoneInfo("Asia/Tashkent")
ANNOUNCE_HOUR = 23
ANNOUNCE_MINUTE = 59

REF_BONUS_COINS = 50
BOOK_BONUS_COINS = 20

DB_DIR = "/data" if os.path.isdir("/data") else "."
DB_PATH = os.path.join(DB_DIR, "kitobhonlik.db")

bot = Bot(token=TOKEN)
dp = Dispatcher()

# --- MA'LUMOTLAR BAZASI (SQLite) ---
conn = sqlite3.connect(DB_PATH, check_same_thread=False)
cur = conn.cursor()

cur.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    custom_name TEXT,
    referred_by INTEGER,
    total_coins INTEGER DEFAULT 0,
    books_count INTEGER DEFAULT 0,
    pages_count INTEGER DEFAULT 0
)
""")

cur.execute("""
CREATE TABLE IF NOT EXISTS monthly_stats (
    user_id INTEGER,
    month_key TEXT,
    coins INTEGER DEFAULT 0,
    books INTEGER DEFAULT 0,
    pages INTEGER DEFAULT 0,
    PRIMARY KEY (user_id, month_key)
)
""")

cur.execute("""
CREATE TABLE IF NOT EXISTS monthly_announcements (
    month_key TEXT PRIMARY KEY,
    announced_at TEXT
)
""")
conn.commit()


def now_uz() -> datetime:
    return datetime.now(TZ)


def current_month_key() -> str:
    return now_uz().strftime("%Y-%m")


def is_last_day_of_month(dt: datetime) -> bool:
    last_day = calendar.monthrange(dt.year, dt.month)[1]
    return dt.day == last_day


def get_display_name(user_id: int, fallback: str) -> str:
    cur.execute("SELECT custom_name FROM users WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    if row and row[0]:
        return row[0]
    return fallback


def add_coins_and_stats(user_id: int, coins: int = 0, books: int = 0, pages: int = 0):
    month_key = current_month_key()
    cur.execute("""
        UPDATE users
        SET total_coins = total_coins + ?,
            books_count = books_count + ?,
            pages_count = pages_count + ?
        WHERE user_id = ?
    """, (coins, books, pages, user_id))

    cur.execute("""
        INSERT INTO monthly_stats (user_id, month_key, coins, books, pages)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(user_id, month_key) DO UPDATE SET
            coins = coins + excluded.coins,
            books = books + excluded.books,
            pages = pages + excluded.pages
    """, (user_id, month_key, coins, books, pages))
    conn.commit()


# --- HOLATLAR (FSM) ---
class UserStates(StatesGroup):
    book_name = State()
    pages = State()
    new_name = State()


# --- ASOSIY MENYU ---
def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➕ Kitob qo'shish"), KeyboardButton(text="🏆 Oy yakuni reytingi")],
            [KeyboardButton(text="👥 Do'stlarni chaqirish"), KeyboardButton(text="👤 Mening profilim")],
            [KeyboardButton(text="✏️ Ismni o'zgartirish")],
        ],
        resize_keyboard=True,
    )


# --- /start VA REFERAL TANGA ---
@dp.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject):
    user_id = message.from_user.id
    tg_name = message.from_user.full_name
    args = command.args

    cur.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,))
    exists = cur.fetchone()

    if not exists:
        referred_by = None
        if args and args.startswith("ref_"):
            try:
                ref_id = int(args.split("_")[1])
                if ref_id != user_id:
                    cur.execute("SELECT user_id FROM users WHERE user_id = ?", (ref_id,))
                    if cur.fetchone():
                        referred_by = ref_id
            except ValueError:
                pass

        cur.execute(
            "INSERT INTO users (user_id, custom_name, referred_by) VALUES (?, ?, ?)",
            (user_id, tg_name, referred_by),
        )
        conn.commit()

        if referred_by:
            add_coins_and_stats(referred_by, coins=REF_BONUS_COINS)
            inviter_name = get_display_name(referred_by, "Do'stingiz")
            try:
                await bot.send_message(
                    referred_by,
                    f"🪙 Tabriklaymiz, <b>{inviter_name}</b>! Sizning taklifingiz bilan <b>{tg_name}</b> qo'shildi va sizga <b>+{REF_BONUS_COINS} tanga</b> berildi!",
                    parse_mode="HTML",
                )
            except Exception:
                pass

    name = get_display_name(user_id, tg_name)
    await message.answer(
        f"Assalomu alaykum, <b>{name}</b>!\n\n"
        f"📚 <b>«Kitobhonlik manbayi»</b>ga xush kelibsiz.\n"
        f"• Do'st chaqirsangiz: <b>+{REF_BONUS_COINS} tanga</b>\n"
        f"• Kitob qo'shsangiz: <b>+{BOOK_BONUS_COINS} tanga</b>\n"
        f"• Oy oxirida eng ko'p tanga to'plagan ishtirokchi <b>1-o'rinda</b> chiqadi.",
        reply_markup=main_menu(),
        parse_mode="HTML",
    )


# --- ISMNI O'ZGARTIRISH ---
@dp.message(F.text == "✏️ Ismni o'zgartirish")
async def ask_new_name(message: Message, state: FSMContext):
    await message.answer("Reyting va xabarlarda qaysi ismingiz bilan chaqirilishni xohlaysiz?")
    await state.set_state(UserStates.new_name)


@dp.message(UserStates.new_name)
async def save_new_name(message: Message, state: FSMContext):
    new_name = (message.text or "").strip()[:50]
    if not new_name:
        await message.answer("Iltimos, bo'sh bo'lmagan ism kiriting.")
        return

    cur.execute("UPDATE users SET custom_name = ? WHERE user_id = ?", (new_name, message.from_user.id))
    conn.commit()
    await state.clear()
    await message.answer(f"✅ Endi sizni <b>{new_name}</b> deb chaqiramiz!", parse_mode="HTML")


# --- REFERAL HAVOLA ---
@dp.message(F.text == "👥 Do'stlarni chaqirish")
async def invite_friends(message: Message):
    user_id = message.from_user.id
    name = get_display_name(user_id, message.from_user.full_name)
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"

    cur.execute("SELECT COUNT(*) FROM users WHERE referred_by = ?", (user_id,))
    invited_count = cur.fetchone()[0]

    await message.answer(
        f"🔗 <b>{name}</b>, sizning shaxsiy taklif havolangiz:\n"
        f"{ref_link}\n\n"
        f"Har bir yangi do'st uchun <b>+{REF_BONUS_COINS} tanga</b> olasiz.\n"
        f"👥 Taklif qilgan do'stlaringiz: <b>{invited_count} ta</b>",
        parse_mode="HTML",
    )


# --- KITOB QO'SHISH ---
@dp.message(F.text == "➕ Kitob qo'shish")
async def start_add_book(message: Message, state: FSMContext):
    name = get_display_name(message.from_user.id, message.from_user.full_name)
    await message.answer(f"📖 <b>{name}</b>, o'qigan kitobingiz nomini yozing:", parse_mode="HTML")
    await state.set_state(UserStates.book_name)


@dp.message(UserStates.book_name)
async def process_book_name(message: Message, state: FSMContext):
    await state.update_data(book_name=(message.text or "").strip())
    await message.answer("🔢 Necha sahifa o'qidingiz? (Faqat raqam yozing):")
    await state.set_state(UserStates.pages)


@dp.message(UserStates.pages)
async def process_pages(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("Iltimos, sahifalar sonini musbat raqam bilan kiriting (masalan: 240).")
        return

    pages = int(raw)
    data = await state.get_data()
    book_name = data["book_name"]
    user_id = message.from_user.id
    name = get_display_name(user_id, message.from_user.full_name)

    add_coins_and_stats(user_id, coins=BOOK_BONUS_COINS, books=1, pages=pages)
    await state.clear()

    await message.answer(
        f"✅ Barakalla, <b>{name}</b>!\n"
        f"«{book_name}» ({pages} bet) qo'shildi va sizga <b>+{BOOK_BONUS_COINS} tanga</b> berildi.",
        parse_mode="HTML",
    )


# --- OY YAKUNI REYTINGI ---
@dp.message(F.text == "🏆 Oy yakuni reytingi")
async def monthly_rating(message: Message):
    month_key = current_month_key()
    cur.execute("""
        SELECT u.user_id, u.custom_name, m.coins, m.books, m.pages
        FROM monthly_stats m
        JOIN users u ON u.user_id = m.user_id
        WHERE m.month_key = ?
        ORDER BY m.coins DESC, m.books DESC, m.pages DESC
        LIMIT 10
    """, (month_key,))
    rows = cur.fetchall()

    if not rows:
        await message.answer(f"📅 <b>{month_key}</b> oyi uchun hali tanga yig'ilmagan.", parse_mode="HTML")
        return

    medals = ["🥇", "🥈", "🥉"]
    text = f"🏆 <b>«Kitobhonlik manbayi» — {month_key} oyi reytingi</b>\n\n"

    for idx, (uid, cname, coins, books, pages) in enumerate(rows, start=1):
        display_name = cname or f"Foydalanuvchi {uid}"
        prefix = medals[idx - 1] if idx <= 3 else f"{idx}."
        winner_tag = " — <b>G'OLIB</b>" if idx == 1 else ""
        text += f"{prefix} <b>{display_name}</b>{winner_tag} — 🪙 {coins} tanga ({books} kitob, {pages} bet)\n"

    await message.answer(text, parse_mode="HTML")


# --- PROFIL ---
@dp.message(F.text == "👤 Mening profilim")
async def profile(message: Message):
    user_id = message.from_user.id
    name = get_display_name(user_id, message.from_user.full_name)
    month_key = current_month_key()

    cur.execute("SELECT total_coins, books_count, pages_count FROM users WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    total_coins, total_books, total_pages = row if row else (0, 0, 0)

    cur.execute(
        "SELECT coins, books FROM monthly_stats WHERE user_id = ? AND month_key = ?",
        (user_id, month_key),
    )
    m_row = cur.fetchone()
    m_coins, m_books = m_row if m_row else (0, 0)

    await message.answer(
        f"👤 <b>{name}</b>\n\n"
        f"📅 Shu oy ({month_key}): <b>{m_coins} tanga</b> ({m_books} kitob)\n"
        f"🪙 Jami tangalar: <b>{total_coins}</b>\n"
        f"📚 Jami kitoblar: <b>{total_books} ta</b> ({total_pages} bet)",
        parse_mode="HTML",
    )


# --- KANAL/GURUHGA AVTOMATIK G'OLIB E'LON QILISH ---
async def announce_monthly_winner(month_key: str):
    cur.execute("""
        SELECT u.user_id, u.custom_name, m.coins, m.books, m.pages
        FROM monthly_stats m
        JOIN users u ON u.user_id = m.user_id
        WHERE m.month_key = ?
        ORDER BY m.coins DESC, m.books DESC, m.pages DESC
        LIMIT 3
    """, (month_key,))
    top_rows = cur.fetchall()

    if not top_rows:
        return

    winner_id, winner_name, winner_coins, _, _ = top_rows[0]
    winner_display = winner_name or f"Foydalanuvchi {winner_id}"

    medals = ["🥇", "🥈", "🥉"]
    lines = [
        f"🎉 <b>«Kitobhonlik manbayi» — {month_key} OYI YAKUNI!</b>",
        f"👑 Mutlaq g'olib: <b>{winner_display}</b> — 🪙 <b>{winner_coins} tanga</b>!\n",
        "<b>Sovrindorlar:</b>",
    ]
    for i, (uid, cname, coins, books, pages) in enumerate(top_rows):
        d_name = cname or f"Foydalanuvchi {uid}"
        lines.append(f"{medals[i]} <b>{d_name}</b> — {coins} tanga ({books} kitob, {pages} bet)")

    await bot.send_message(GROUP_ID, "\n".join(lines), parse_mode="HTML")

    cur.execute(
        "INSERT OR IGNORE INTO monthly_announcements (month_key, announced_at) VALUES (?, ?)",
        (month_key, now_uz().isoformat()),
    )
    conn.commit()


async def monthly_scheduler():
    while True:
        now = now_uz()
        month_key = now.strftime("%Y-%m")

        if is_last_day_of_month(now) and (now.hour, now.minute) >= (ANNOUNCE_HOUR, ANNOUNCE_MINUTE):
            cur.execute("SELECT month_key FROM monthly_announcements WHERE month_key = ?", (month_key,))
            if not cur.fetchone():
                try:
                    await announce_monthly_winner(month_key)
                except Exception as e:
                    print(f"G'olibni e'lon qilishda xato: {e}")

        await asyncio.sleep(30)


async def main():
    asyncio.create_task(monthly_scheduler())
    print(f"Kitobhonlik manbayi ishga tushdi. DB: {DB_PATH}")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
