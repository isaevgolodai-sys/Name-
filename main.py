#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import asyncio
import sqlite3
import json
import os
import sys
import shutil
import subprocess
import time
import re
from datetime import datetime, timedelta
from pathlib import Path

from aiogram import Bot, Dispatcher, types, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton,
    BotCommand, FSInputFile, ReplyKeyboardRemove
)
from aiogram.filters import Command, CommandStart
from aiogram.enums import ParseMode
from aiogram.utils.keyboard import ReplyKeyboardBuilder
from aiogram.utils.media_group import MediaGroupBuilder
from aiogram.client.default import DefaultBotProperties

# ==================== КОНФИГ ====================
IS_MIRROR_MODE = '--mirror' in sys.argv

SHARED_DB_PATH = '/app/data/westvideo.db'
MEDIA_DIR = '/app/media'
MIRRORS_DIR = '/app/mirrors'
BACKUP_DIR = '/app/data/backups'

for path in [MEDIA_DIR, MIRRORS_DIR, BACKUP_DIR,
             f'{MEDIA_DIR}/menu', f'{MEDIA_DIR}/content/video',
             f'{MEDIA_DIR}/content/photo', f'{MEDIA_DIR}/content/video_vip',
             f'{MEDIA_DIR}/content/photo_vip', f'{MEDIA_DIR}/products',
             f'{MEDIA_DIR}/payments']:
    os.makedirs(path, exist_ok=True)

if IS_MIRROR_MODE:
    BOT_FOLDER = os.path.dirname(os.path.abspath(__file__))
    token_file = os.path.join(BOT_FOLDER, 'token.txt')
    with open(token_file, 'r') as f:
        BOT_TOKEN = f.read().strip()
    
    CONFIG_FILE = os.path.join(BOT_FOLDER, 'config.py')
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r') as f:
            exec(f.read())
    else:
        REQUIRED_CHANNEL = "vipka_solomki"
        ADMIN_IDS = [5981327989, 8600715607]
else:
    BOT_TOKEN = "8297157886:AAExE1i7RJ7CkdCkNNg4Or0cN4zYsUjZ9m0"
    ADMIN_IDS = [5981327989, 8600715607]
    REQUIRED_CHANNEL = "vipka_solomki"

SUPPORT_USERNAME = "kiosyke_ebet"
TIKTOK_REWARD = 10
REFERRAL_REWARD = 3
MAX_MIRRORS = 2  # Максимум 2 зеркала

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

subscription_cache = {}
user_languages = {}
admin_sessions = {}
_cached_bot_username = None
_own_mirror_record = None
tiktok_album_cache = {}
db_lock = asyncio.Lock()

# ==================== БД ====================
def get_db():
    return sqlite3.connect(SHARED_DB_PATH, check_same_thread=False)

def init_db():
    conn = get_db()
    c = conn.cursor()
    
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY, username TEXT, display_name TEXT,
        diamonds INTEGER DEFAULT 8, is_premium INTEGER DEFAULT 0,
        premium_until TIMESTAMP, last_bonus TIMESTAMP, is_banned INTEGER DEFAULT 0,
        ban_until TIMESTAMP, ban_reason TEXT, referrer_id INTEGER,
        total_referrals INTEGER DEFAULT 0, language TEXT DEFAULT 'ru',
        passed_antibot INTEGER DEFAULT 0
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS content (
        id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, file_path TEXT,
        is_vip INTEGER DEFAULT 0, file_hash TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS viewed_content (
        user_id INTEGER, content_id INTEGER, content_type TEXT,
        viewed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, content_id, content_type)
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS pending_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, diamonds INTEGER,
        status TEXT DEFAULT 'pending', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        photo_file_id TEXT, payment_type TEXT, extra_data TEXT, source_bot TEXT,
        payment_id TEXT, photo_path TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS support_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, message TEXT,
        is_read INTEGER DEFAULT 0, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        source_bot TEXT, is_appeal INTEGER DEFAULT 0
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY, value TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS promo_codes (
        code TEXT PRIMARY KEY, diamonds INTEGER, uses_left INTEGER,
        expires TIMESTAMP, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS promo_activations (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, promo_code TEXT,
        activated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS screenshot_tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, screenshots TEXT,
        status TEXT DEFAULT 'pending', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        source_bot TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS user_tasks (
        user_id INTEGER, task_type TEXT, completed_at TIMESTAMP,
        UNIQUE(user_id, task_type, completed_at)
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS mirrors (
        id INTEGER PRIMARY KEY AUTOINCREMENT, bot_username TEXT UNIQUE,
        bot_token TEXT, owner_id INTEGER, is_active INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        mirror_depth INTEGER DEFAULT 0
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY, name TEXT, description TEXT,
        price_rub INTEGER DEFAULT 0, price_stars INTEGER DEFAULT 0,
        is_active INTEGER DEFAULT 1
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS product_content (
        id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER,
        file_path TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS product_purchases (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, product_id INTEGER,
        status TEXT DEFAULT 'pending', payment_method TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS user_product_access (
        user_id INTEGER, product_id INTEGER,
        purchased_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, product_id)
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS channel_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
        status TEXT DEFAULT 'pending', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        source_bot TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS referrals (
        id INTEGER PRIMARY KEY AUTOINCREMENT, referrer_id INTEGER,
        referred_id INTEGER UNIQUE, reward_given INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS localization (
        key TEXT PRIMARY KEY, ru TEXT, en TEXT
    )''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS notifications_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT, source_bot TEXT, event_type TEXT,
        user_id INTEGER, data TEXT, is_sent INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    products = [(1, '🍼 ДЕТСКОЕ'), (2, '♥️ 0-8 ЛЕТ'), (3, '🔞 10-18 ЛЕТ'), (4, '🌟 ОБЩИЙ ПАК')]
    for pid, name in products:
        c.execute("INSERT OR IGNORE INTO products (id, name, is_active) VALUES (?, ?, 1)", (pid, name))
    
    defaults = [
        ('price_10', '50'), ('price_20', '90'), ('price_30', '130'), ('price_40', '170'),
        ('price_50', '200'), ('price_100', '350'), ('premium_price', '499'),
        ('private_channel_price', '299'), ('private_channel_link', ''),
        ('admin_password', '42304230aA'), ('card_number', '1234 5678 9012 3456'),
        ('card_holder', 'John Doe'), ('subscription_check_enabled', '0'),
        ('subscription_channel', REQUIRED_CHANNEL), ('referral_reward', '3'),
        ('photo_welcome', ''), ('video_welcome', ''), ('photo_buy', ''), ('video_buy', ''),
        ('photo_vip', ''), ('video_vip', ''), ('photo_profile', ''), ('video_profile', ''),
        ('photo_support', ''), ('video_support', ''), ('notifications_enabled', '1')
    ]
    for k, v in defaults:
        c.execute("INSERT OR IGNORE INTO settings VALUES (?, ?)", (k, v))
    
    loc_defaults = [
        ('main_menu', '🏠 ГЛАВНОЕ МЕНЮ', '🏠 MAIN MENU'),
        ('watch_photo', '📸 Смотреть фото', '📸 Watch photo'),
        ('watch_video', '🎥 Смотреть видео', '🎥 Watch video'),
        ('vip_content', '👑 VIP контент', '👑 VIP content'),
        ('profile', '👤 Профиль', '👤 Profile'),
        ('buy_diamonds', '💎 Купить алмазы', '💎 Buy diamonds'),
        ('premium', '⭐ Premium подписка', '⭐ Premium'),
        ('private_channel', '🔒 Приватный канал', '🔒 Private channel'),
        ('promo', '🎁 Промокод', '🎁 Promo code'),
        ('earn', '💰 Заработать', '💰 Earn'),
        ('categories', '📋 Категории', '📋 Categories'),
        ('tiktok', '📸 Задание TikTok', '📸 TikTok task'),
        ('support', '❓ Поддержка', '❓ Support'),
        ('change_lang', '🌐 Сменить язык', '🌐 Change language')
    ]
    for k, ru, en in loc_defaults:
        c.execute("INSERT OR IGNORE INTO localization VALUES (?, ?, ?)", (k, ru, en))
    
    conn.commit()
    conn.close()
    logger.info("✅ База данных инициализирована")

init_db()

# ==================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ====================

async def get_bot_username():
    global _cached_bot_username
    if _cached_bot_username is None:
        me = await bot.get_me()
        _cached_bot_username = me.username
    return _cached_bot_username

def get_bot_username_sync():
    global _cached_bot_username
    if _cached_bot_username is None:
        try:
            loop = asyncio.get_running_loop()
            future = asyncio.run_coroutine_threadsafe(bot.get_me(), loop)
            me = future.result(timeout=5)
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            me = loop.run_until_complete(bot.get_me())
            loop.close()
        _cached_bot_username = me.username
    return _cached_bot_username

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS or user_id in admin_sessions

def add_admin_session(user_id: int):
    admin_sessions[user_id] = datetime.now() + timedelta(hours=24)

def get_setting(key: str, as_int: bool = False):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT value FROM settings WHERE key = ?", (key,))
    r = c.fetchone()
    conn.close()
    if not r:
        return None
    return int(r[0]) if as_int else r[0]

def set_setting(key: str, value: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, str(value)))
    conn.commit()
    conn.close()

def get_diamonds(user_id: int) -> int:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT diamonds FROM users WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    return r[0] if r else 8

def update_diamonds(user_id: int, amount: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO users (user_id, diamonds) VALUES (?, 8)", (user_id,))
    c.execute("UPDATE users SET diamonds = diamonds + ? WHERE user_id = ?", (amount, user_id))
    conn.commit()
    conn.close()

def is_premium(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT is_premium, premium_until FROM users WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    if r and r[0] == 1:
        if r[1] and datetime.fromisoformat(r[1]) < datetime.now():
            return False
        return True
    return False

def set_premium(user_id: int, days: int):
    until = (datetime.now() + timedelta(days=days)).isoformat() if days > 0 else None
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET is_premium = 1, premium_until = ? WHERE user_id = ?", (until, user_id))
    conn.commit()
    conn.close()

def remove_premium(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET is_premium = 0, premium_until = NULL WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def is_banned(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT is_banned, ban_until FROM users WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    if r and r[0] == 1:
        if r[1] and datetime.fromisoformat(r[1]) > datetime.now():
            return True
    return False

def ban_user(user_id: int, days: int, reason: str):
    until = None if days == 0 else (datetime.now() + timedelta(days=days)).isoformat()
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET is_banned = 1, ban_until = ?, ban_reason = ? WHERE user_id = ?", (until, reason, user_id))
    conn.commit()
    conn.close()

def unban_user(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET is_banned = 0, ban_until = NULL, ban_reason = NULL WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def can_get_daily_bonus(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT last_bonus FROM users WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    if not r or not r[0]:
        return True
    return datetime.now() - datetime.fromisoformat(r[0]) > timedelta(days=1)

def set_daily_bonus(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET last_bonus = ? WHERE user_id = ?", (datetime.now().isoformat(), user_id))
    conn.commit()
    conn.close()

def get_vip_watch_count(user_id: int) -> int:
    today = datetime.now().date().isoformat()
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM viewed_content WHERE user_id = ? AND content_type = 'video' AND date(viewed_at) = ?", (user_id, today))
    count = c.fetchone()[0]
    conn.close()
    return count

def mark_vip_watched(user_id: int, content_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO viewed_content (user_id, content_id, content_type) VALUES (?, ?, 'video')", (user_id, content_id))
    conn.commit()
    conn.close()

def get_unwatched_content(user_id: int, content_type: str, is_vip: bool = False):
    conn = get_db()
    c = conn.cursor()
    c.execute("""SELECT id, file_path FROM content 
                 WHERE type = ? AND is_vip = ? 
                 AND id NOT IN (SELECT content_id FROM viewed_content WHERE user_id = ? AND content_type = ?)
                 ORDER BY RANDOM() LIMIT 1""",
              (content_type, 1 if is_vip else 0, user_id, content_type))
    rows = c.fetchall()
    conn.close()
    return rows

def mark_content_viewed(user_id: int, content_id: int, content_type: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO viewed_content (user_id, content_id, content_type) VALUES (?, ?, ?)", 
              (user_id, content_id, content_type))
    conn.commit()
    conn.close()

async def download_media(file_id: str, file_type: str, is_vip: bool = False, menu_key: str = None, product_id: int = None) -> str:
    file_info = await bot.get_file(file_id)
    ext = 'mp4' if file_type == 'video' else 'jpg'
    
    if menu_key:
        folder = f'{MEDIA_DIR}/menu'
        os.makedirs(folder, exist_ok=True)
        fname = f'{folder}/{menu_key}.{ext}'
    elif product_id:
        folder = f'{MEDIA_DIR}/products/{product_id}'
        os.makedirs(folder, exist_ok=True)
        fname = f'{folder}/{datetime.now().strftime("%Y%m%d_%H%M%S")}.{ext}'
    else:
        sub = 'video_vip' if (file_type == 'video' and is_vip) else 'video' if file_type == 'video' else 'photo_vip' if is_vip else 'photo'
        folder = f'{MEDIA_DIR}/content/{sub}'
        os.makedirs(folder, exist_ok=True)
        fname = f'{folder}/{datetime.now().strftime("%Y%m%d_%H%M%S")}.{ext}'
    
    await bot.download_file(file_info.file_path, fname)
    return fname

def add_content_to_db(content_type: str, file_path: str, is_vip: int = 0):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO content (type, file_path, is_vip) VALUES (?, ?, ?)",
              (content_type, file_path, is_vip))
    conn.commit()
    conn.close()

# ==================== ПРОДУКТЫ ====================

def get_products():
    conn = get_db()
    c = conn.cursor()
    rows = c.execute("SELECT id, name, price_rub, price_stars FROM products WHERE is_active = 1 ORDER BY id").fetchall()
    conn.close()
    return rows

def get_product_content(product_id: int):
    conn = get_db()
    c = conn.cursor()
    rows = c.execute("SELECT file_path FROM product_content WHERE product_id = ?", (product_id,)).fetchall()
    conn.close()
    return rows

def add_product_content(product_id: int, file_path: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO product_content (product_id, file_path) VALUES (?, ?)", (product_id, file_path))
    conn.commit()
    conn.close()

def clear_product_content(product_id: int):
    videos = get_product_content(product_id)
    for v in videos:
        if os.path.exists(v[0]):
            os.remove(v[0])
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM product_content WHERE product_id = ?", (product_id,))
    conn.commit()
    conn.close()

def set_product_price(product_id: int, rub: int, stars: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE products SET price_rub = ?, price_stars = ? WHERE id = ?", (rub, stars, product_id))
    conn.commit()
    conn.close()

def user_has_product_access(user_id: int, product_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT 1 FROM user_product_access WHERE user_id = ? AND product_id = ?", (user_id, product_id))
    r = c.fetchone()
    conn.close()
    return r is not None

def grant_product_access(user_id: int, product_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO user_product_access (user_id, product_id) VALUES (?, ?)", (user_id, product_id))
    conn.commit()
    conn.close()

def add_product_purchase(user_id: int, product_id: int, method: str) -> int:
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO product_purchases (user_id, product_id, payment_method) VALUES (?, ?, ?)",
              (user_id, product_id, method))
    conn.commit()
    pid = c.lastrowid
    conn.close()
    return pid

def get_pending_product_purchases():
    conn = get_db()
    c = conn.cursor()
    rows = c.execute("SELECT id, user_id, product_id, payment_method, created_at FROM product_purchases WHERE status = 'pending'").fetchall()
    conn.close()
    return rows

def approve_product_purchase(purchase_id: int, user_id: int, product_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE product_purchases SET status = 'approved' WHERE id = ?", (purchase_id,))
    grant_product_access(user_id, product_id)
    conn.commit()
    conn.close()

def reject_product_purchase(purchase_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE product_purchases SET status = 'rejected' WHERE id = ?", (purchase_id,))
    conn.commit()
    conn.close()

# ==================== ПЛАТЕЖИ ====================

def generate_payment_id() -> str:
    random_num = random.randint(100000, 999999)
    return f"#SOLOMKA_{random_num}"

async def save_payment_photo(file_id: str, payment_id: str) -> str:
    try:
        file_info = await bot.get_file(file_id)
        path = f"{MEDIA_DIR}/payments/{payment_id}.jpg"
        os.makedirs(f"{MEDIA_DIR}/payments", exist_ok=True)
        await bot.download_file(file_info.file_path, path)
        return path
    except Exception as e:
        logger.error(f"Ошибка сохранения фото чека: {e}")
        return None

def add_pending_payment(user_id: int, diamonds: int, photo_file_id: str, payment_type: str, extra_data: dict = None, payment_id: str = None, photo_path: str = None):
    conn = get_db()
    c = conn.cursor()
    source = get_bot_username_sync()
    c.execute('''INSERT INTO pending_payments 
                 (user_id, diamonds, photo_file_id, payment_type, extra_data, source_bot, payment_id, photo_path) 
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
              (user_id, diamonds, photo_file_id, payment_type, json.dumps(extra_data) if extra_data else None, source, payment_id, photo_path))
    conn.commit()
    conn.close()
    
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_photo(admin_id, photo_file_id, caption=f"💰 НОВЫЙ ПЛАТЕЖ!\n👤 ID: {user_id}\n📦 {payment_type}\n🆔 {payment_id}")
        except:
            pass

def get_pending_payments():
    conn = get_db()
    c = conn.cursor()
    c.execute('''SELECT id, user_id, diamonds, photo_file_id, payment_type, extra_data, source_bot, created_at, payment_id, photo_path 
                 FROM pending_payments WHERE status = 'pending' ORDER BY id DESC''')
    rows = c.fetchall()
    conn.close()
    return rows

def get_payment_info(payment_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT user_id, diamonds, payment_type, extra_data, source_bot, photo_path FROM pending_payments WHERE id = ?", (payment_id,))
    r = c.fetchone()
    conn.close()
    return r

def approve_payment(payment_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE pending_payments SET status = 'approved' WHERE id = ?", (payment_id,))
    conn.commit()
    conn.close()

def reject_payment(payment_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE pending_payments SET status = 'rejected' WHERE id = ?", (payment_id,))
    conn.commit()
    conn.close()

# ==================== ПОДДЕРЖКА ====================

def add_support_message(user_id: int, message: str, is_appeal: bool = False):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO support_messages (user_id, message, source_bot, is_appeal) VALUES (?, ?, ?, ?)",
              (user_id, message, get_bot_username_sync(), 1 if is_appeal else 0))
    conn.commit()
    conn.close()
    
    for admin_id in ADMIN_IDS:
        try:
            asyncio.create_task(bot.send_message(admin_id, f"📨 СООБЩЕНИЕ ОТ {user_id}" + (" (АППЕЛЯЦИЯ)" if is_appeal else "")))
        except:
            pass

def get_unread_support_messages():
    conn = get_db()
    c = conn.cursor()
    rows = c.execute("SELECT id, user_id, message, created_at, source_bot, is_appeal FROM support_messages WHERE is_read = 0 ORDER BY id DESC").fetchall()
    conn.close()
    return rows

def mark_support_read(msg_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE support_messages SET is_read = 1 WHERE id = ?", (msg_id,))
    conn.commit()
    conn.close()

# ==================== TIKTOK ====================

def has_pending_tiktok(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT id FROM screenshot_tasks WHERE user_id = ? AND status = 'pending'", (user_id,))
    r = c.fetchone()
    conn.close()
    return r is not None

def can_do_tiktok(user_id: int) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT completed_at FROM user_tasks WHERE user_id = ? AND task_type = 'tiktok' AND date(completed_at) = date('now')", (user_id,))
    r = c.fetchone()
    conn.close()
    return r is None

def save_tiktok_task(user_id: int, screenshots: list):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO screenshot_tasks (user_id, screenshots, source_bot) VALUES (?, ?, ?)",
              (user_id, json.dumps(screenshots), get_bot_username_sync()))
    conn.commit()
    conn.close()
    
    for admin_id in ADMIN_IDS:
        try:
            asyncio.create_task(bot.send_message(admin_id, f"📸 TIKTOK ЗАДАНИЕ ОТ {user_id}"))
        except:
            pass

def get_pending_tiktok():
    conn = get_db()
    c = conn.cursor()
    rows = c.execute("SELECT id, user_id, screenshots, created_at, source_bot FROM screenshot_tasks WHERE status = 'pending'").fetchall()
    conn.close()
    return rows

def approve_tiktok(task_id: int, user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE screenshot_tasks SET status = 'approved' WHERE id = ?", (task_id,))
    c.execute("UPDATE users SET diamonds = diamonds + ? WHERE user_id = ?", (TIKTOK_REWARD, user_id))
    c.execute("INSERT INTO user_tasks (user_id, task_type, completed_at) VALUES (?, 'tiktok', ?)",
              (user_id, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def reject_tiktok(task_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE screenshot_tasks SET status = 'rejected' WHERE id = ?", (task_id,))
    conn.commit()
    conn.close()

# ==================== ПРОМОКОДЫ ====================

def add_promo(code: str, diamonds: int, uses: int, expires: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO promo_codes (code, diamonds, uses_left, expires) VALUES (?, ?, ?, ?)",
              (code, diamonds, uses, expires))
    conn.commit()
    conn.close()

def get_promo(code: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT diamonds, uses_left, expires FROM promo_codes WHERE code = ?", (code,))
    r = c.fetchone()
    conn.close()
    return r

def use_promo(code: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE promo_codes SET uses_left = uses_left - 1 WHERE code = ?", (code,))
    conn.commit()
    conn.close()

def has_activated_promo(user_id: int, code: str) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM promo_activations WHERE user_id = ? AND promo_code = ?", (user_id, code))
    r = c.fetchone()[0]
    conn.close()
    return r > 0

def add_promo_activation(user_id: int, code: str):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO promo_activations (user_id, promo_code) VALUES (?, ?)", (user_id, code))
    conn.commit()
    conn.close()

# ==================== ПРИВАТНЫЙ КАНАЛ ====================

def add_channel_request(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO channel_requests (user_id, source_bot) VALUES (?, ?)",
              (user_id, get_bot_username_sync()))
    conn.commit()
    conn.close()
    
    for admin_id in ADMIN_IDS:
        try:
            asyncio.create_task(bot.send_message(admin_id, f"🔒 ЗАПРОС НА КАНАЛ ОТ {user_id}"))
        except:
            pass

def get_channel_requests():
    conn = get_db()
    c = conn.cursor()
    rows = c.execute("SELECT id, user_id, created_at, source_bot FROM channel_requests WHERE status = 'pending'").fetchall()
    conn.close()
    return rows

def approve_channel_request(request_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE channel_requests SET status = 'approved' WHERE id = ?", (request_id,))
    conn.commit()
    conn.close()

# ==================== ПОЛЬЗОВАТЕЛИ ====================

def get_all_users():
    conn = get_db()
    c = conn.cursor()
    rows = c.execute("SELECT user_id, username, display_name, diamonds, is_banned FROM users").fetchall()
    conn.close()
    return rows

def get_user_by_id(user_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT user_id, username, display_name, diamonds, is_banned, is_premium FROM users WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()
    return row

def search_users(query: str):
    conn = get_db()
    c = conn.cursor()
    if query.isdigit():
        c.execute("SELECT user_id, username, display_name, diamonds, is_banned, is_premium FROM users WHERE user_id = ?", (int(query),))
    else:
        c.execute("SELECT user_id, username, display_name, diamonds, is_banned, is_premium FROM users WHERE username LIKE ? OR display_name LIKE ?",
                  (f"%{query.lstrip('@')}%", f"%{query.lstrip('@')}%"))
    rows = c.fetchmany(5)
    conn.close()
    return rows

# ==================== ЗЕРКАЛА (ТОЛЬКО 2) ====================

def register_self_as_mirror():
    global _own_mirror_record
    
    username = get_bot_username_sync()
    if username == "unknown":
        return None
    
    conn = get_db()
    c = conn.cursor()
    
    c.execute("SELECT id, mirror_depth FROM mirrors WHERE bot_username = ?", (username,))
    row = c.fetchone()
    
    if not row:
        depth = 0
        if IS_MIRROR_MODE:
            parent = os.environ.get('PARENT_MIRROR')
            if parent:
                c.execute("SELECT mirror_depth FROM mirrors WHERE bot_username = ?", (parent,))
                parent_row = c.fetchone()
                if parent_row:
                    depth = parent_row[0] + 1
        
        c.execute("INSERT INTO mirrors (bot_username, bot_token, owner_id, mirror_depth) VALUES (?, ?, ?, ?)",
                  (username, BOT_TOKEN, 0, depth))
        conn.commit()
        c.execute("SELECT id, mirror_depth FROM mirrors WHERE bot_username = ?", (username,))
        row = c.fetchone()
    
    conn.close()
    
    if row:
        _own_mirror_record = {'id': row[0], 'mirror_depth': row[1]}
        logger.info(f"🪞 Зеркало @{username} зарегистрировано (глубина: {row[1]})")
        return _own_mirror_record
    return None

def get_mirrors():
    conn = get_db()
    c = conn.cursor()
    my_username = get_bot_username_sync()
    c.execute("SELECT id, bot_username, bot_token, owner_id, mirror_depth FROM mirrors WHERE is_active = 1 AND bot_username != ?", (my_username,))
    rows = c.fetchall()
    conn.close()
    return rows

def get_mirror_count() -> int:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM mirrors WHERE is_active = 1")
    count = c.fetchone()[0]
    conn.close()
    return count

def mirror_exists(username: str) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM mirrors WHERE bot_username = ?", (username,))
    cnt = c.fetchone()[0]
    conn.close()
    return cnt > 0

def register_mirror(username: str, token: str, owner_id: int, depth: int = 0):
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT INTO mirrors (bot_username, bot_token, owner_id, created_at, mirror_depth) VALUES (?, ?, ?, ?, ?)",
              (username, token, owner_id, datetime.now().isoformat(), depth))
    conn.commit()
    conn.close()

def delete_mirror(mirror_id: int):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM mirrors WHERE id = ?", (mirror_id,))
    conn.commit()
    conn.close()

def is_mirror_running(username: str) -> bool:
    pid_file = f'{MIRRORS_DIR}/{username}/bot.pid'
    if not os.path.exists(pid_file):
        return False
    try:
        with open(pid_file, 'r') as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return True
    except:
        return False

async def start_mirror_process(token: str, username: str, parent_depth: int = 0) -> bool:
    try:
        folder = f'{MIRRORS_DIR}/{username}'
        os.makedirs(folder, exist_ok=True)
        
        current_file = os.path.abspath(__file__)
        target_file = f'{folder}/bot.py'
        
        with open(current_file, 'r', encoding='utf-8') as f:
            content = f.read()
        
        content = content.replace("SHARED_DB_PATH = '/app/data/westvideo.db'", 
                                  f"SHARED_DB_PATH = '{SHARED_DB_PATH}'")
        
        with open(target_file, 'w', encoding='utf-8') as f:
            f.write(content)
        
        with open(f'{folder}/token.txt', 'w', encoding='utf-8') as f:
            f.write(token)
        
        with open(f'{folder}/config.py', 'w', encoding='utf-8') as f:
            f.write(f'REQUIRED_CHANNEL = "{REQUIRED_CHANNEL}"\n')
            f.write(f'ADMIN_IDS = {ADMIN_IDS}\n')
        
        await stop_mirror(username)
        await asyncio.sleep(2)
        
        log_file = open(f'{folder}/mirror.log', 'w')
        
        env = os.environ.copy()
        env['PYTHONPATH'] = ':'.join(sys.path)
        env['PARENT_MIRROR'] = get_bot_username_sync()
        
        process = subprocess.Popen(
            [sys.executable, target_file, '--mirror'],
            stdout=log_file,
            stderr=log_file,
            cwd=folder,
            env=env,
            start_new_session=True
        )
        
        with open(f'{folder}/bot.pid', 'w') as f:
            f.write(str(process.pid))
        
        await asyncio.sleep(8)
        
        test_bot = Bot(token=token)
        try:
            me = await test_bot.get_me()
            if me.username != username:
                raise Exception("Username mismatch")
            await test_bot.session.close()
            logger.info(f"✅ Зеркало @{username} запущено")
            return True
        except Exception as e:
            logger.error(f"❌ Зеркало @{username} не отвечает: {e}")
            await stop_mirror(username)
            return False
            
    except Exception as e:
        logger.error(f"Ошибка запуска: {e}")
        return False

async def stop_mirror(username: str):
    folder = f'{MIRRORS_DIR}/{username}'
    pid_file = f'{folder}/bot.pid'
    if os.path.exists(pid_file):
        try:
            with open(pid_file, 'r') as f:
                pid = int(f.read().strip())
            os.kill(pid, 15)
            await asyncio.sleep(2)
            if os.path.exists(pid_file):
                os.remove(pid_file)
        except:
            pass

async def watch_mirrors():
    while True:
        try:
            mirrors = get_mirrors()
            for mid, username, token, owner_id, depth in mirrors:
                if not is_mirror_running(username):
                    logger.warning(f"⚠️ Зеркало @{username} упало! Перезапуск...")
                    await start_mirror_process(token, username, depth)
                    await asyncio.sleep(5)
            await asyncio.sleep(30)
        except Exception as e:
            logger.error(f"watch_mirrors: {e}")
            await asyncio.sleep(60)

# ==================== ПРОВЕРКА ПОДПИСКИ ====================

def is_sub_check_enabled() -> bool:
    return get_setting('subscription_check_enabled', as_int=True) == 1

def get_sub_channel() -> str:
    return get_setting('subscription_channel') or REQUIRED_CHANNEL

async def is_subscribed(user_id: int, channel: str) -> bool:
    try:
        member = await bot.get_chat_member(f"@{channel}", user_id)
        return member.status in ['member', 'administrator', 'creator']
    except:
        return False

async def check_sub(message: types.Message) -> bool:
    if not is_sub_check_enabled():
        return True
    
    user_id = message.from_user.id
    if user_id in subscription_cache and subscription_cache[user_id]:
        return True
    
    if await is_subscribed(user_id, get_sub_channel()):
        subscription_cache[user_id] = True
        return True
    
    channel = get_sub_channel()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 ПОДПИСАТЬСЯ", url=f"https://t.me/{channel}")],
        [InlineKeyboardButton(text="✅ ПРОВЕРИТЬ", callback_data="check_sub")]
    ])
    await message.answer(f"🔒 ПОДПИШИТЕСЬ: @{channel}", reply_markup=kb)
    return False

# ==================== ЛОКАЛИЗАЦИЯ ====================

def get_lang(user_id: int) -> str:
    if user_id in user_languages:
        return user_languages[user_id]
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT language FROM users WHERE user_id = ?", (user_id,))
    r = c.fetchone()
    conn.close()
    lang = r[0] if r else 'ru'
    user_languages[user_id] = lang
    return lang

def set_lang(user_id: int, lang: str):
    if lang not in ('ru', 'en'):
        lang = 'ru'
    user_languages[user_id] = lang
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE users SET language = ? WHERE user_id = ?", (lang, user_id))
    conn.commit()
    conn.close()

def loc(key: str, user_id: int) -> str:
    lang = get_lang(user_id)
    if lang not in ('ru', 'en'):
        lang = 'ru'
    
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT ru, en FROM localization WHERE key = ?", (key,))
    row = c.fetchone()
    conn.close()
    
    if not row:
        return key
    return row[0] if lang == 'ru' else row[1]

# ==================== КЛАВИАТУРЫ ====================

def get_main_kb(user_id: int):
    builder = ReplyKeyboardBuilder()
    builder.row(KeyboardButton(text=loc('watch_photo', user_id)), KeyboardButton(text=loc('watch_video', user_id)))
    builder.row(KeyboardButton(text=loc('vip_content', user_id)), KeyboardButton(text=loc('premium', user_id)))
    builder.row(KeyboardButton(text=loc('buy_diamonds', user_id)), KeyboardButton(text=loc('promo', user_id)))
    builder.row(KeyboardButton(text=loc('private_channel', user_id)), KeyboardButton(text=loc('support', user_id)))
    builder.row(KeyboardButton(text=loc('profile', user_id)), KeyboardButton(text=loc('earn', user_id)))
    builder.row(KeyboardButton(text=loc('tiktok', user_id)), KeyboardButton(text=loc('categories', user_id)))
    builder.row(KeyboardButton(text="👑 Админ панель"), KeyboardButton(text=loc('change_lang', user_id)))
    builder.row(KeyboardButton(text="🏠 Главное меню"), KeyboardButton(text="🔄 Обновить"))
    builder.row(KeyboardButton(text="❌ Отмена"))
    return builder.as_markup(resize_keyboard=True)

def get_admin_kb():
    builder = ReplyKeyboardBuilder()
    builder.row(KeyboardButton(text="➕ Добавить видео"), KeyboardButton(text="➕ Добавить VIP видео"))
    builder.row(KeyboardButton(text="➕ Добавить фото"), KeyboardButton(text="➕ Добавить VIP фото"))
    builder.row(KeyboardButton(text="💰 Изменить цены"), KeyboardButton(text="💳 Реквизиты"))
    builder.row(KeyboardButton(text="💰 Запросы на оплату"), KeyboardButton(text="💎 Выдать алмазы"))
    builder.row(KeyboardButton(text="⭐ Выдать Premium"), KeyboardButton(text="🔒 Приватный канал (админ)"))
    builder.row(KeyboardButton(text="🖼️ Сменить медиа"), KeyboardButton(text="📨 Рассылка"))
    builder.row(KeyboardButton(text="👥 Все пользователи"), KeyboardButton(text="🔍 Поиск пользователя"))
    builder.row(KeyboardButton(text="📊 Статистика"), KeyboardButton(text="🎁 Промокоды (админ)"))
    builder.row(KeyboardButton(text="📩 Сообщения"), KeyboardButton(text="📸 Проверить задания"))
    builder.row(KeyboardButton(text="🛒 Управление магазином"), KeyboardButton(text="💾 Бэкап"))
    builder.row(KeyboardButton(text="🚫 Бан/Разбан"), KeyboardButton(text="🏠 Главное меню"))
    builder.row(KeyboardButton(text="❌ Отмена"))
    return builder.as_markup(resize_keyboard=True)

def get_cancel_kb():
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="❌ Отмена")]], resize_keyboard=True)

# ==================== STATES ====================

class AddContent(StatesGroup): waiting = State()
class AdminAuth(StatesGroup): waiting = State()
class GiveDiamonds(StatesGroup): waiting_id = State(); waiting_amount = State()
class GivePremium(StatesGroup): waiting_id = State(); waiting_days = State()
class Broadcast(StatesGroup): waiting = State(); confirm = State()
class CreatePromo(StatesGroup): code = State(); diamonds = State(); uses = State(); days = State()
class ActivatePromo(StatesGroup): waiting = State()
class SupportMsg(StatesGroup): waiting = State()
class TikTokTask(StatesGroup): waiting = State()
class SearchUser(StatesGroup): waiting = State()
class PaymentPhoto(StatesGroup): waiting = State()
class ChangePrice(StatesGroup): ptype = State(); val = State()
class ChangeCard(StatesGroup): num = State(); holder = State()
class ChangeMedia(StatesGroup): waiting = State()
class PrivateChannelPrice(StatesGroup): waiting = State()
class PrivateChannelLink(StatesGroup): waiting = State()
class AddProductContent(StatesGroup): waiting_product = State(); waiting_file = State()
class SetProductPrice(StatesGroup): waiting_product = State(); waiting_rub = State(); waiting_stars = State()
class BanUserState(StatesGroup): waiting_id = State(); waiting_days = State(); waiting_reason = State()
class AdminReply(StatesGroup): waiting_reply = State()
class AdminMessage(StatesGroup): waiting = State()
class CreateMirror(StatesGroup): waiting_token = State()

# ==================== ОСНОВНЫЕ ОБРАБОТЧИКИ ====================

@dp.callback_query(F.data == "check_sub")
async def sub_callback(callback: types.CallbackQuery):
    if await is_subscribed(callback.from_user.id, get_sub_channel()):
        subscription_cache[callback.from_user.id] = True
        await callback.answer("✅ Подписка подтверждена!")
        await callback.message.delete()
        await send_main(callback.message)
    else:
        await callback.answer("❌ Не подписаны!", show_alert=True)

async def send_main(message: types.Message):
    user_id = message.from_user.id
    if is_banned(user_id):
        await message.answer("❌ ВЫ ЗАБАНЕНЫ!")
        return
    
    if is_sub_check_enabled() and not await is_subscribed(user_id, get_sub_channel()):
        channel = get_sub_channel()
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📢 ПОДПИСАТЬСЯ", url=f"https://t.me/{channel}")],
            [InlineKeyboardButton(text="✅ ПРОВЕРИТЬ", callback_data="check_sub")]
        ])
        await message.answer(f"🔒 ПОДПИШИТЕСЬ НА КАНАЛ: @{channel}", reply_markup=kb)
        return
    
    channel = get_sub_channel()
    text = (f"🏠 ГЛАВНОЕ МЕНЮ\n\n"
            f"💎 АЛМАЗЫ: {get_diamonds(user_id)}\n"
            f"⭐ PREMIUM: {'✅ ДА' if is_premium(user_id) else '❌ НЕТ'}\n\n"
            f"📢 НАШ КАНАЛ: @{channel}")
    
    welcome_media = get_setting('photo_welcome') or get_setting('video_welcome')
    if welcome_media and os.path.exists(welcome_media):
        if welcome_media.endswith('.mp4'):
            await message.answer_video(FSInputFile(welcome_media), caption=text, reply_markup=get_main_kb(user_id))
        else:
            await message.answer_photo(FSInputFile(welcome_media), caption=text, reply_markup=get_main_kb(user_id))
    else:
        await message.answer(text, reply_markup=get_main_kb(user_id))

@dp.message(CommandStart())
async def start(message: types.Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id
    
    args = message.text.split()
    if len(args) > 1 and args[1].startswith('ref_'):
        try:
            ref = int(args[1].replace('ref_', ''))
            if ref != user_id:
                conn = get_db()
                c = conn.cursor()
                c.execute("SELECT referrer_id FROM users WHERE user_id = ?", (user_id,))
                if not c.fetchone():
                    c.execute("UPDATE users SET referrer_id = ? WHERE user_id = ?", (ref, user_id))
                    c.execute("INSERT OR IGNORE INTO referrals (referrer_id, referred_id) VALUES (?, ?)", (ref, user_id))
                    reward = get_setting('referral_reward', as_int=True) or REFERRAL_REWARD
                    update_diamonds(ref, reward)
                    c.execute("UPDATE users SET total_referrals = total_referrals + 1 WHERE user_id = ?", (ref,))
                    await bot.send_message(ref, f"🎉 +{reward}💎 ЗА РЕФЕРАЛА!")
                conn.commit()
                conn.close()
        except:
            pass
    
    conn = get_db()
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO users (user_id, username, display_name, diamonds) VALUES (?, ?, ?, 8)",
              (user_id, message.from_user.username or 'нет', message.from_user.first_name))
    conn.commit()
    conn.close()
    
    if is_banned(user_id):
        await message.answer("❌ ВЫ ЗАБАНЕНЫ!")
        return
    if not await check_sub(message):
        return
    await send_main(message)

@dp.message(F.text.in_(["🏠 Главное меню", "❌ Отмена"]))
async def main_menu(message: types.Message, state: FSMContext):
    await state.clear()
    if is_banned(message.from_user.id):
        await message.answer("❌ ВЫ ЗАБАНЕНЫ!")
        return
    if not await check_sub(message):
        return
    await send_main(message)

@dp.message(F.text == "🔄 Обновить")
async def refresh(message: types.Message):
    if is_banned(message.from_user.id):
        await message.answer("❌ ВЫ ЗАБАНЕНЫ!")
        return
    subscription_cache.pop(message.from_user.id, None)
    if not await check_sub(message):
        return
    await send_main(message)

# ==================== КОНТЕНТ ====================

async def send_video_fast(message: types.Message, file_path: str, caption: str = ""):
    try:
        video_file = FSInputFile(file_path)
        await message.answer_video(video=video_file, caption=caption, supports_streaming=True)
    except Exception as e:
        await message.answer("❌ Ошибка при отправке видео")

@dp.message(F.text.in_(["📸 Смотреть фото", "📸 Watch photo"]))
async def watch_photo(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    user_id = message.from_user.id
    if get_diamonds(user_id) < 1:
        return await message.answer("❌ Нужно 1💎")
    photos = get_unwatched_content(user_id, 'photo')
    if not photos:
        return await message.answer("❌ Нет новых фото")
    pid, path = photos[0]
    if not os.path.exists(path):
        return await message.answer("❌ Файл не найден")
    update_diamonds(user_id, -1)
    mark_content_viewed(user_id, pid, 'photo')
    await message.answer_photo(FSInputFile(path), caption=f"🖼️ -1💎 | 💎 {get_diamonds(user_id)}")

@dp.message(F.text.in_(["🎥 Смотреть видео", "🎥 Watch video"]))
async def watch_video(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    user_id = message.from_user.id
    if get_diamonds(user_id) < 2:
        return await message.answer("❌ Нужно 2💎")
    videos = get_unwatched_content(user_id, 'video')
    if not videos:
        return await message.answer("❌ Нет новых видео")
    vid, path = videos[0]
    if not os.path.exists(path):
        return await message.answer("❌ Файл не найден")
    update_diamonds(user_id, -2)
    mark_content_viewed(user_id, vid, 'video')
    await send_video_fast(message, path, f"🎬 -2💎 | 💎 {get_diamonds(user_id)}")

@dp.message(F.text.in_(["👑 VIP контент", "👑 VIP content"]))
async def vip_content(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    user_id = message.from_user.id
    if not is_premium(user_id):
        return await message.answer("❌ Только для Premium пользователей!")
    
    vip_media = get_setting('photo_vip') or get_setting('video_vip')
    if vip_media and os.path.exists(vip_media):
        if vip_media.endswith('.mp4'):
            await message.answer_video(FSInputFile(vip_media))
        else:
            await message.answer_photo(FSInputFile(vip_media))
    
    if can_get_daily_bonus(user_id):
        update_diamonds(user_id, 5)
        set_daily_bonus(user_id)
        await message.answer(f"🎁 ЕЖЕДНЕВНЫЙ VIP БОНУС: +5💎 | 💎 {get_diamonds(user_id)}")
    
    watched_today = get_vip_watch_count(user_id)
    if watched_today >= 5:
        return await message.answer("❌ Вы уже посмотрели 5 VIP видео сегодня! Лимит на сегодня исчерпан.")
    
    videos = get_unwatched_content(user_id, 'video', is_vip=True)
    if not videos:
        return await message.answer("❌ Нет VIP видео")
    vid, path = videos[0]
    if not os.path.exists(path):
        return await message.answer("❌ Файл не найден")
    mark_vip_watched(user_id, vid)
    await send_video_fast(message, path, f"👑 VIP ВИДЕО ({watched_today + 1}/5)")

# ==================== ПРОФИЛЬ ====================

@dp.message(F.text.in_(["👤 Профиль", "👤 Profile"]))
async def profile(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    user_id = message.from_user.id
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT total_referrals FROM users WHERE user_id = ?", (user_id,))
    refs = c.fetchone()
    conn.close()
    me = await bot.get_me()
    channel = get_sub_channel()
    text = (f"👤 ПРОФИЛЬ\n\n"
            f"🆔 ID: {user_id}\n"
            f"💎 АЛМАЗЫ: {get_diamonds(user_id)}\n"
            f"⭐ PREMIUM: {'✅ ДА' if is_premium(user_id) else '❌ НЕТ'}\n"
            f"👥 РЕФЕРАЛОВ: {refs[0] if refs else 0}\n"
            f"🔗 РЕФЕРАЛЬНАЯ ССЫЛКА: t.me/{me.username}?start=ref_{user_id}\n\n"
            f"📢 НАШ КАНАЛ: @{channel}")
    
    profile_media = get_setting('photo_profile') or get_setting('video_profile')
    if profile_media and os.path.exists(profile_media):
        if profile_media.endswith('.mp4'):
            await message.answer_video(FSInputFile(profile_media), caption=text)
        else:
            await message.answer_photo(FSInputFile(profile_media), caption=text)
    else:
        await message.answer(text)

# ==================== ЗАРАБОТАТЬ (НОВОЕ МЕНЮ) ====================

@dp.message(F.text.in_(["💰 Заработать", "💰 Earn"]))
async def earn_menu(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👥 РЕФЕРАЛЬНАЯ СИСТЕМА", callback_data="earn_ref")],
        [InlineKeyboardButton(text="📸 ЗАДАНИЕ TIKTOK", callback_data="earn_tiktok")],
        [InlineKeyboardButton(text="🪞 СОЗДАТЬ ЗЕРКАЛО", callback_data="earn_mirror")]
    ])
    await message.answer("💰 **СПОСОБЫ ЗАРАБОТКА**\n\n"
                         f"👥 **РЕФЕРАЛЫ:** +{get_setting('referral_reward', as_int=True) or REFERRAL_REWARD}💎 за друга\n"
                         f"📸 **TIKTOK:** +{TIKTOK_REWARD}💎 за задание\n"
                         f"🪞 **ЗЕРКАЛО:** +3💎 за создание (макс. {MAX_MIRRORS} зеркал)", 
                         reply_markup=kb, parse_mode="HTML")

@dp.callback_query(F.data == "earn_ref")
async def earn_ref(callback: types.CallbackQuery):
    me = await bot.get_me()
    reward = get_setting('referral_reward', as_int=True) or REFERRAL_REWARD
    await callback.answer()
    await callback.message.answer(f"👥 **РЕФЕРАЛЬНАЯ СИСТЕМА**\n\n"
                                  f"💰 ЗА КАЖДОГО ПРИГЛАШЕННОГО: +{reward}💎\n\n"
                                  f"🔗 ВАША ССЫЛКА:\n"
                                  f"`t.me/{me.username}?start=ref_{callback.from_user.id}`\n\n"
                                  f"📤 ПРОСТО ПЕРЕШЛИТЕ ЭТУ ССЫЛКУ ДРУЗЬЯМ!",
                                  parse_mode="HTML")

@dp.callback_query(F.data == "earn_tiktok")
async def earn_tiktok(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    await callback.message.answer("📸 **ЗАДАНИЕ TIKTOK**\n\n"
                                  f"1️⃣ В ПОИСКЕ TIKTOK НАПИШИТЕ: детское питание\n"
                                  f"2️⃣ ПОД 10 ВИДЕО НАПИШИТЕ КОММЕНТАРИЙ:\n"
                                  f"🔞♥ @{REQUIRED_CHANNEL} лучший ♥🔞\n"
                                  f"3️⃣ ОБЯЗАТЕЛЬНО ПОСТАВЬТЕ ЛАЙК НА СВОЙ КОММЕНТАРИЙ\n"
                                  f"4️⃣ СДЕЛАЙТЕ 10 СКРИНШОТОВ (ЛАЙК ДОЛЖЕН БЫТЬ ВИДЕН)\n"
                                  f"5️⃣ ОТПРАВЬТЕ ВСЕ 10 СКРИНШОТОВ ОДНИМ СООБЩЕНИЕМ\n\n"
                                  f"💰 НАГРАДА: {TIKTOK_REWARD}💎\n\n"
                                  f"⏰ МОЖНО ВЫПОЛНЯТЬ 1 РАЗ В ДЕНЬ", 
                                  parse_mode="HTML")
    await callback.message.answer("📸 ОТПРАВЬТЕ 10 СКРИНШОТОВ ОДНИМ СООБЩЕНИЕМ:", reply_markup=get_cancel_kb())
    await state.set_state(TikTokTask.waiting)

@dp.callback_query(F.data == "earn_mirror")
async def earn_mirror(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    
    current_mirrors = get_mirror_count()
    if current_mirrors >= MAX_MIRRORS:
        await callback.message.answer(f"❌ ДОСТИГНУТ ЛИМИТ ЗЕРКАЛ! МАКСИМУМ: {MAX_MIRRORS}")
        return
    
    mirror = register_self_as_mirror()
    current_depth = mirror.get('mirror_depth', 0) if mirror else 0
    
    await state.set_state(CreateMirror.waiting_token)
    await callback.message.answer(
        "🪞 **СОЗДАНИЕ ЗЕРКАЛА**\n\n"
        "1️⃣ ПЕРЕЙДИТЕ К @BotFather\n"
        "2️⃣ ОТПРАВЬТЕ КОМАНДУ /newbot\n"
        "3️⃣ ПРИДУМАЙТЕ ИМЯ БОТА\n"
        "4️⃣ ПРИДУМАЙТЕ USERNAME (ДОЛЖЕН ЗАКАНЧИВАТЬСЯ НА 'bot')\n"
        "5️⃣ СКОПИРУЙТЕ ТОКЕН\n"
        "6️⃣ ОТПРАВЬТЕ ТОКЕН СЮДА\n\n"
        f"💰 НАГРАДА: 3💎\n"
        f"📊 ДОСТУПНО МЕСТ: {MAX_MIRRORS - current_mirrors}/{MAX_MIRRORS}\n"
        f"🪞 ТЕКУЩАЯ ГЛУБИНА: {current_depth}\n\n"
        "❌ Отмена - отменить",
        reply_markup=get_cancel_kb(),
        parse_mode="HTML"
    )

@dp.message(CreateMirror.waiting_token)
async def create_mirror_token(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await send_main(message)
        return
    
    token = message.text.strip()
    user_id = message.from_user.id
    
    if token == BOT_TOKEN:
        await message.answer("❌ НЕЛЬЗЯ ИСПОЛЬЗОВАТЬ ТОКЕН ГЛАВНОГО БОТА!")
        return
    
    current_mirrors = get_mirror_count()
    if current_mirrors >= MAX_MIRRORS:
        await message.answer(f"❌ ДОСТИГНУТ ЛИМИТ ЗЕРКАЛ! МАКСИМУМ: {MAX_MIRRORS}")
        await state.clear()
        return
    
    try:
        test_bot = Bot(token=token)
        me = await test_bot.get_me()
        username = me.username
        await test_bot.session.close()
    except Exception as e:
        return await message.answer(f"❌ НЕВЕРНЫЙ ТОКЕН! ОШИБКА: {e}")
    
    if mirror_exists(username):
        return await message.answer(f"❌ ЗЕРКАЛО @{username} УЖЕ СУЩЕСТВУЕТ!")
    
    mirror = register_self_as_mirror()
    current_depth = mirror.get('mirror_depth', 0) if mirror else 0
    
    register_mirror(username, token, user_id, current_depth + 1)
    success = await start_mirror_process(token, username, current_depth + 1)
    
    if success:
        update_diamonds(user_id, 3)
        await message.answer(f"✅ ЗЕРКАЛО @{username} ЗАПУЩЕНО!\n💰 +3💎")
    else:
        await message.answer(f"❌ ОШИБКА ЗАПУСКА @{username}")
    
    await state.clear()

# ==================== TIKTOK ОБРАБОТЧИК ====================

@dp.message(TikTokTask.waiting, F.media_group_id)
async def tiktok_album(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await send_main(message)
        return
    
    gid = message.media_group_id
    if gid not in tiktok_album_cache:
        tiktok_album_cache[gid] = []
    tiktok_album_cache[gid].append(message)
    
    if len(tiktok_album_cache[gid]) >= 10:
        screens = []
        for m in tiktok_album_cache[gid]:
            if m.photo:
                screens.append(m.photo[-1].file_id)
        if len(screens) >= 10:
            save_tiktok_task(message.from_user.id, screens[:10])
            await message.answer("✅ ЗАДАНИЕ ОТПРАВЛЕНО НА ПРОВЕРКУ!", reply_markup=get_main_kb(message.from_user.id))
        del tiktok_album_cache[gid]
        await state.clear()

@dp.message(TikTokTask.waiting)
async def tiktok_not_album(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await send_main(message)
    else:
        await message.answer("📸 ОТПРАВЬТЕ 10 СКРИНШОТОВ ОДНИМ СООБЩЕНИЕМ (ВЫДЕЛИТЕ ВСЕ 10 ФОТО И ОТПРАВЬТЕ РАЗОМ)!")

# ==================== ПОКУПКА АЛМАЗОВ ====================

@dp.message(F.text.in_(["💎 Купить алмазы", "💎 Buy diamonds"]))
async def buy_diamonds(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    
    buttons = [
        [InlineKeyboardButton(text=f"10💎 - {get_setting('price_10')}₽", callback_data="diam_10")],
        [InlineKeyboardButton(text=f"20💎 - {get_setting('price_20')}₽", callback_data="diam_20")],
        [InlineKeyboardButton(text=f"30💎 - {get_setting('price_30')}₽", callback_data="diam_30")],
        [InlineKeyboardButton(text=f"40💎 - {get_setting('price_40')}₽", callback_data="diam_40")],
        [InlineKeyboardButton(text=f"50💎 - {get_setting('price_50')}₽", callback_data="diam_50")],
        [InlineKeyboardButton(text=f"100💎 - {get_setting('price_100')}₽", callback_data="diam_100")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    
    buy_media = get_setting('photo_buy') or get_setting('video_buy')
    if buy_media and os.path.exists(buy_media):
        if buy_media.endswith('.mp4'):
            await message.answer_video(FSInputFile(buy_media), caption="💰 ВЫБЕРИТЕ КОЛИЧЕСТВО АЛМАЗОВ:", reply_markup=kb)
        else:
            await message.answer_photo(FSInputFile(buy_media), caption="💰 ВЫБЕРИТЕ КОЛИЧЕСТВО АЛМАЗОВ:", reply_markup=kb)
    else:
        await message.answer("💰 ВЫБЕРИТЕ КОЛИЧЕСТВО АЛМАЗОВ:", reply_markup=kb)

@dp.callback_query(F.data.startswith("diam_"))
async def diam_selected(callback: types.CallbackQuery, state: FSMContext):
    diam = int(callback.data.split("_")[1])
    payment_id = generate_payment_id()
    
    await state.update_data(diam=diam, payment_type='diamonds', payment_id=payment_id)
    price = get_setting(f'price_{diam}')
    
    text = (f"🔞 ВНИМАНИЕ! ТОВАР 18+ 🔞\n\n"
            f"💎 АЛМАЗЫ: {diam} шт\n"
            f"💰 ЦЕНА: {price} ₽\n\n"
            f"💳 РЕКВИЗИТЫ ДЛЯ ОПЛАТЫ:\n"
            f"{get_setting('card_number')} | {get_setting('card_holder')}\n\n"
            f"🆔 ВАШ ID ДЛЯ ОПЛАТЫ: <code>{payment_id}</code>\n"
            f"📌 ВСТАВЬТЕ ЭТОТ ID В КОММЕНТАРИЙ К ПЕРЕВОДУ!\n\n"
            f"📌 ПОСЛЕ ОПЛАТЫ НАЖМИТЕ «✅ Я ОПЛАТИЛ» И ОТПРАВЬТЕ ЧЕК")
    
    buttons = [
        [InlineKeyboardButton(text="📋 СКОПИРОВАТЬ ID", callback_data=f"copy_id_{payment_id}")],
        [InlineKeyboardButton(text="✅ СОВЕРШИТЬ ОПЛАТУ", callback_data="paid")],
        [InlineKeyboardButton(text="❌ ОТМЕНА", callback_data="cancel_payment")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await callback.answer()
    await callback.message.answer(text, reply_markup=kb, parse_mode="HTML")

@dp.callback_query(F.data.startswith("copy_id_"))
async def copy_payment_id(callback: types.CallbackQuery):
    payment_id = callback.data.split("_")[2]
    await callback.answer(f"✅ ID {payment_id} СКОПИРОВАН!", show_alert=True)

@dp.message(F.text.in_(["⭐ Premium подписка", "⭐ Premium"]))
async def premium_info(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    price = get_setting('premium_price', as_int=True) or 499
    payment_id = generate_payment_id()
    
    text = (f"🔞 ВНИМАНИЕ! ПОДПИСКА 18+ 🔞\n\n"
            f"⭐ VIP ПОДПИСКА (30 ДНЕЙ)\n\n"
            f"▫️ ДОСТУП К VIP-КОНТЕНТУ В БОТЕ\n"
            f"▫️ 5 VIP ВИДЕО КАЖДЫЙ ДЕНЬ\n"
            f"▫️ ЕЖЕДНЕВНЫЙ БОНУС 5💎\n"
            f"▫️ ПРИОРИТЕТНАЯ ПОДДЕРЖКА\n\n"
            f"💰 ЦЕНА: {price} ₽\n\n"
            f"💳 РЕКВИЗИТЫ ДЛЯ ОПЛАТЫ:\n"
            f"{get_setting('card_number')} | {get_setting('card_holder')}\n\n"
            f"🆔 ВАШ ID ДЛЯ ОПЛАТЫ: <code>{payment_id}</code>\n"
            f"📌 ВСТАВЬТЕ ЭТОТ ID В КОММЕНТАРИЙ К ПЕРЕВОДУ!\n\n"
            f"📌 ПОСЛЕ ОПЛАТЫ НАЖМИТЕ «✅ Я ОПЛАТИЛ» И ОТПРАВЬТЕ ЧЕК")
    
    buttons = [
        [InlineKeyboardButton(text="📋 СКОПИРОВАТЬ ID", callback_data=f"copy_id_{payment_id}")],
        [InlineKeyboardButton(text="✅ СОВЕРШИТЬ ОПЛАТУ", callback_data="paid_premium")],
        [InlineKeyboardButton(text="❌ ОТМЕНА", callback_data="cancel_payment")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")

@dp.message(F.text.in_(["🔒 Приватный канал", "🔒 Private channel"]))
async def private_channel(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    price = get_setting('private_channel_price', as_int=True) or 299
    payment_id = generate_payment_id()
    
    text = (f"🔞 ВНИМАНИЕ! КОНТЕНТ 18+ 🔞\n\n"
            f"🔒 ПРИВАТНЫЙ КАНАЛ (30 ДНЕЙ)\n\n"
            f"▫️ 30+ ЭКСКЛЮЗИВНЫХ ВИДЕО КАЖДЫЙ ДЕНЬ\n"
            f"▫️ ДОСТУП В ЗАКРЫТЫЙ TELEGRAM КАНАЛ\n"
            f"▫️ НОВИНКИ СРАЗУ ПОСЛЕ ВЫХОДА\n"
            f"▫️ БЕЗ РЕКЛАМЫ\n\n"
            f"💰 ЦЕНА: {price} ₽\n\n"
            f"💳 РЕКВИЗИТЫ ДЛЯ ОПЛАТЫ:\n"
            f"{get_setting('card_number')} | {get_setting('card_holder')}\n\n"
            f"🆔 ВАШ ID ДЛЯ ОПЛАТЫ: <code>{payment_id}</code>\n"
            f"📌 ВСТАВЬТЕ ЭТОТ ID В КОММЕНТАРИЙ К ПЕРЕВОДУ!\n\n"
            f"📌 ПОСЛЕ ОПЛАТЫ ВЫ ПОЛУЧИТЕ ССЫЛКУ НА КАНАЛ")
    
    buttons = [
        [InlineKeyboardButton(text="📋 СКОПИРОВАТЬ ID", callback_data=f"copy_id_{payment_id}")],
        [InlineKeyboardButton(text="✅ СОВЕРШИТЬ ОПЛАТУ", callback_data="paid_channel")],
        [InlineKeyboardButton(text="❌ ОТМЕНА", callback_data="cancel_payment")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer(text, reply_markup=kb, parse_mode="HTML")

@dp.callback_query(F.data == "paid_premium")
async def paid_premium(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    payment_id = data.get('payment_id', generate_payment_id())
    await state.update_data(payment_type='premium', payment_id=payment_id)
    await callback.message.answer("📸 ОТПРАВЬТЕ ФОТО ЧЕКА ДЛЯ ПОДТВЕРЖДЕНИЯ:", reply_markup=get_cancel_kb())
    await state.set_state(PaymentPhoto.waiting)

@dp.callback_query(F.data == "paid_channel")
async def paid_channel(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    payment_id = data.get('payment_id', generate_payment_id())
    await state.update_data(payment_type='channel', payment_id=payment_id)
    await callback.message.answer("📸 ОТПРАВЬТЕ ФОТО ЧЕКА ДЛЯ ПОДТВЕРЖДЕНИЯ:", reply_markup=get_cancel_kb())
    await state.set_state(PaymentPhoto.waiting)

@dp.callback_query(F.data == "paid")
async def paid_general(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    payment_id = data.get('payment_id', generate_payment_id())
    await state.update_data(payment_id=payment_id)
    await callback.message.answer("📸 ОТПРАВЬТЕ ФОТО ЧЕКА ДЛЯ ПОДТВЕРЖДЕНИЯ:", reply_markup=get_cancel_kb())
    await state.set_state(PaymentPhoto.waiting)

@dp.callback_query(F.data == "cancel_payment")
async def cancel_payment(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.answer("❌ ОПЛАТА ОТМЕНЕНА")
    await callback.message.delete()
    await send_main(callback.message)

@dp.message(PaymentPhoto.waiting, F.photo)
async def payment_photo(message: types.Message, state: FSMContext):
    data = await state.get_data()
    payment_type = data.get('payment_type', 'diamonds')
    diamonds = data.get('diam', 0)
    extra = data.get('extra', None)
    payment_id = data.get('payment_id', generate_payment_id())
    
    photo_file_id = message.photo[-1].file_id
    photo_path = await save_payment_photo(photo_file_id, payment_id)
    
    add_pending_payment(message.from_user.id, diamonds, photo_file_id, payment_type, extra, payment_id, photo_path)
    await message.answer("✅ ЗАПРОС ОТПРАВЛЕН! ОЖИДАЙТЕ ПОДТВЕРЖДЕНИЯ.", reply_markup=get_main_kb(message.from_user.id))
    await state.clear()

@dp.message(PaymentPhoto.waiting)
async def payment_not_photo(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await send_main(message)
    else:
        await message.answer("📸 ОТПРАВЬТЕ ФОТО ЧЕКА!")

# ==================== КАТЕГОРИИ (ПАКИ) ====================

@dp.message(F.text.in_(["📋 Категории", "📋 Categories"]))
async def categories(message: types.Message):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    
    products = get_products()
    
    if not products:
        await message.answer("📦 ПАКИ ВРЕМЕННО НЕДОСТУПНЫ")
        return
    
    buttons = []
    for pid, name, price_rub, price_stars in products:
        if user_has_product_access(message.from_user.id, pid):
            price_text = "✅ УЖЕ КУПЛЕНО"
        else:
            price_text = f"{price_rub}₽"
            if price_stars > 0:
                price_text += f" / {price_stars}⭐"
        buttons.append([InlineKeyboardButton(text=f"{name} - {price_text}", callback_data=f"buy_pack_{pid}")])
    
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer("📦 ВЫБЕРИТЕ ПАК ДЛЯ ПОКУПКИ:", reply_markup=kb)

@dp.callback_query(F.data.startswith("buy_pack_"))
async def buy_pack(callback: types.CallbackQuery, state: FSMContext):
    pack_id = int(callback.data.split("_")[2])
    
    if user_has_product_access(callback.from_user.id, pack_id):
        await callback.answer("❌ У ВАС УЖЕ ЕСТЬ ЭТОТ ПАК!", show_alert=True)
        return
    
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT name, price_rub, price_stars FROM products WHERE id = ?", (pack_id,))
    row = c.fetchone()
    conn.close()
    
    if not row:
        await callback.answer("❌ ПАК НЕ НАЙДЕН!", show_alert=True)
        return
    
    name = row[0]
    price_rub = row[1] or 0
    price_stars = row[2] or 0
    payment_id = generate_payment_id()
    
    await state.update_data(
        payment_type='category',
        extra={'cat_id': pack_id, 'cat_name': name},
        payment_id=payment_id,
        diamonds=0
    )
    
    text = (f"🔞 ВНИМАНИЕ! ТОВАР 18+ 🔞\n\n"
            f"📦 ПАК \"{name}\"\n"
            f"💰 ЦЕНА: {price_rub} ₽")
    if price_stars > 0:
        text += f" / {price_stars} ⭐"
    text += f"\n\n💳 РЕКВИЗИТЫ ДЛЯ ОПЛАТЫ:\n{get_setting('card_number')} | {get_setting('card_holder')}\n\n"
    text += f"🆔 ВАШ ID ДЛЯ ОПЛАТЫ: <code>{payment_id}</code>\n"
    text += f"📌 ВСТАВЬТЕ ЭТОТ ID В КОММЕНТАРИЙ К ПЕРЕВОДУ!\n\n"
    text += f"📌 ПОСЛЕ ОПЛАТЫ НАЖМИТЕ «✅ Я ОПЛАТИЛ» И ОТПРАВЬТЕ ЧЕК"
    
    buttons = [
        [InlineKeyboardButton(text="📋 СКОПИРОВАТЬ ID", callback_data=f"copy_id_{payment_id}")],
        [InlineKeyboardButton(text="✅ СОВЕРШИТЬ ОПЛАТУ", callback_data=f"pay_pack_{pack_id}")],
        [InlineKeyboardButton(text="❌ ОТМЕНА", callback_data="cancel_payment")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    
    await callback.answer()
    await callback.message.answer(text, reply_markup=kb, parse_mode="HTML")

@dp.callback_query(F.data.startswith("pay_pack_"))
async def pay_pack(callback: types.CallbackQuery, state: FSMContext):
    pack_id = int(callback.data.split("_")[2])
    
    data = await state.get_data()
    payment_id = data.get('payment_id', generate_payment_id())
    
    await state.update_data(
        payment_type='category',
        extra={'cat_id': pack_id},
        payment_id=payment_id
    )
    
    await callback.answer()
    await callback.message.answer("📸 ОТПРАВЬТЕ ФОТО ЧЕКА ДЛЯ ПОДТВЕРЖДЕНИЯ:", reply_markup=get_cancel_kb())
    await state.set_state(PaymentPhoto.waiting)

# ==================== ПРОМОКОД ====================

@dp.message(F.text.in_(["🎁 Промокод", "🎁 Promo code"]))
async def promo_activate_start(message: types.Message, state: FSMContext):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    await message.answer("🎁 ВВЕДИТЕ ПРОМОКОД:", reply_markup=get_cancel_kb())
    await state.set_state(ActivatePromo.waiting)

@dp.message(ActivatePromo.waiting)
async def promo_activate(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await send_main(message)
        return
    code = message.text.strip().upper()
    promo = get_promo(code)
    if not promo:
        return await message.answer("❌ ПРОМОКОД НЕ НАЙДЕН")
    diam, uses, exp = promo
    if exp and datetime.fromisoformat(exp) < datetime.now():
        return await message.answer("❌ ПРОМОКОД ПРОСРОЧЕН")
    if uses <= 0:
        return await message.answer("❌ ПРОМОКОД УЖЕ ИСПОЛЬЗОВАН")
    if has_activated_promo(message.from_user.id, code):
        return await message.answer("❌ ВЫ УЖЕ АКТИВИРОВАЛИ ЭТОТ ПРОМОКОД")
    update_diamonds(message.from_user.id, diam)
    use_promo(code)
    add_promo_activation(message.from_user.id, code)
    await message.answer(f"✅ +{diam}💎 НАЧИСЛЕНЫ!", reply_markup=get_main_kb(message.from_user.id))
    await state.clear()

# ==================== ПОДДЕРЖКА ====================

@dp.message(F.text.in_(["❓ Поддержка", "❓ Support"]))
async def support_start(message: types.Message, state: FSMContext):
    if is_banned(message.from_user.id):
        return
    if not await check_sub(message):
        return
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📨 ОБЫЧНОЕ СООБЩЕНИЕ", callback_data="support_normal")],
        [InlineKeyboardButton(text="👨‍⚖️ АППЕЛЯЦИЯ (ОБЖАЛОВАНИЕ БАНА)", callback_data="support_appeal")]
    ])
    await message.answer("📨 ВЫБЕРИТЕ ТИП ОБРАЩЕНИЯ:", reply_markup=kb)

@dp.callback_query(F.data.startswith("support_"))
async def support_type(callback: types.CallbackQuery, state: FSMContext):
    msg_type = callback.data.split("_")[1]
    is_appeal = (msg_type == "appeal")
    await state.update_data(is_appeal=is_appeal)
    await callback.answer()
    await callback.message.answer("📝 НАПИШИТЕ ВАШЕ СООБЩЕНИЕ:", reply_markup=get_cancel_kb())
    await state.set_state(SupportMsg.waiting)

@dp.message(SupportMsg.waiting)
async def support_send(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await send_main(message)
        return
    
    data = await state.get_data()
    is_appeal = data.get('is_appeal', False)
    
    add_support_message(message.from_user.id, message.text, is_appeal)
    await message.answer("✅ СООБЩЕНИЕ ОТПРАВЛЕНО! МЫ СВЯЖЕМСЯ С ВАМИ В БЛИЖАЙШЕЕ ВРЕМЯ.", reply_markup=get_main_kb(message.from_user.id))
    await state.clear()

# ==================== СМЕНА ЯЗЫКА ====================

@dp.message(F.text.in_(["🌐 Сменить язык", "🌐 Change language"]))
async def change_lang(message: types.Message):
    if is_banned(message.from_user.id):
        return
    buttons = [
        [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang_ru")],
        [InlineKeyboardButton(text="🇬🇧 English", callback_data="lang_en")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer("ВЫБЕРИТЕ ЯЗЫК / CHOOSE LANGUAGE:", reply_markup=kb)

@dp.callback_query(F.data.startswith("lang_"))
async def set_language(callback: types.CallbackQuery):
    lang = callback.data.split("_")[1]
    set_lang(callback.from_user.id, lang)
    await callback.answer()
    await callback.message.answer("✅ ЯЗЫК ИЗМЕНЕН!")
    await send_main(callback.message)

# ==================== АДМИН ПАНЕЛЬ ====================

@dp.message(F.text == "👑 Админ панель")
async def admin_panel(message: types.Message, state: FSMContext):
    if is_admin(message.from_user.id):
        await message.answer("👑 АДМИН ПАНЕЛЬ", reply_markup=get_admin_kb())
    else:
        await message.answer("🔐 ВВЕДИТЕ ПАРОЛЬ ДЛЯ ДОСТУПА К АДМИН ПАНЕЛИ:", reply_markup=get_cancel_kb())
        await state.set_state(AdminAuth.waiting)

@dp.message(AdminAuth.waiting)
async def admin_auth(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await send_main(message)
        return
    if message.text == get_setting('admin_password'):
        add_admin_session(message.from_user.id)
        await message.answer("✅ ДОСТУП К АДМИН ПАНЕЛИ ПОЛУЧЕН НА 24 ЧАСА!", reply_markup=get_admin_kb())
    else:
        await message.answer("❌ НЕВЕРНЫЙ ПАРОЛЬ!")
    await state.clear()

# ==================== АДМИН: ДОБАВЛЕНИЕ КОНТЕНТА ====================

@dp.message(F.text.startswith("➕ Добавить"), lambda m: is_admin(m.from_user.id))
async def add_content_start(message: types.Message, state: FSMContext):
    text = message.text
    is_vip = 1 if "VIP" in text else 0
    content_type = 'video' if 'видео' in text.lower() else 'photo'
    await state.update_data(content_type=content_type, is_vip=is_vip)
    await message.answer(f"📤 ОТПРАВЬТЕ {content_type.upper()} (МОЖНО НЕСКОЛЬКО ПОДРЯД):", reply_markup=get_cancel_kb())
    await state.set_state(AddContent.waiting)

@dp.message(AddContent.waiting, F.video | F.photo)
async def add_content_file(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    data = await state.get_data()
    content_type, is_vip = data['content_type'], data['is_vip']
    file_id = message.video.file_id if message.video else message.photo[-1].file_id
    path = await download_media(file_id, content_type, is_vip=is_vip)
    add_content_to_db(content_type, path, is_vip)
    await message.answer(f"✅ {content_type.upper()} ДОБАВЛЕН! МОЖЕТЕ ОТПРАВИТЬ ЕЩЕ ИЛИ НАЖМИТЕ ❌ ОТМЕНА.", reply_markup=get_cancel_kb())

@dp.message(AddContent.waiting)
async def add_content_invalid(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, None)
    else:
        await message.answer("❌ ОТПРАВЬТЕ ВИДЕО ИЛИ ФОТО!")

# ==================== АДМИН: ЗАПРОСЫ НА ОПЛАТУ ====================

@dp.message(F.text == "💰 Запросы на оплату", lambda m: is_admin(m.from_user.id))
async def pending_payments_admin(message: types.Message):
    payments = get_pending_payments()
    
    if not payments:
        await message.answer("💰 НЕТ ЗАПРОСОВ НА ОПЛАТУ")
        return
    
    for pid, user_id, diamonds, photo, payment_type, extra_json, source_bot, created_at, payment_id, photo_path in payments:
        bot_info = f"🪞 ИЗ БОТА: @{source_bot}" if source_bot and source_bot not in ["unknown", None] else "🪞 ИЗ ЭТОГО БОТА"
        
        if payment_type == 'diamonds':
            text = f"🆔 #{pid}\n👤 ID: {user_id}\n💎 АЛМАЗЫ: {diamonds}\n{bot_info}\n📅 {created_at[:16]}\n🆔 ID ПЛАТЕЖА: {payment_id}"
        elif payment_type == 'premium':
            text = f"🆔 #{pid}\n👤 ID: {user_id}\n⭐ PREMIUM (30 ДНЕЙ)\n{bot_info}\n📅 {created_at[:16]}\n🆔 ID ПЛАТЕЖА: {payment_id}"
        elif payment_type == 'channel':
            text = f"🆔 #{pid}\n👤 ID: {user_id}\n🔒 ПРИВАТНЫЙ КАНАЛ\n{bot_info}\n📅 {created_at[:16]}\n🆔 ID ПЛАТЕЖА: {payment_id}"
        elif payment_type == 'category':
            try:
                extra = json.loads(extra_json) if extra_json else {}
                cat_id = extra.get('cat_id', '?')
                cat_names = {1: "🍼 ДЕТСКОЕ", 2: "♥️ 0-8 ЛЕТ", 3: "🔞 10-18 ЛЕТ", 4: "🌟 ОБЩИЙ ПАК"}
                cat_name = cat_names.get(cat_id, f"ПАК #{cat_id}")
                text = f"🆔 #{pid}\n👤 ID: {user_id}\n📦 ПАК \"{cat_name}\"\n{bot_info}\n📅 {created_at[:16]}\n🆔 ID ПЛАТЕЖА: {payment_id}"
            except:
                text = f"🆔 #{pid}\n👤 ID: {user_id}\n📦 ПАК\n{bot_info}\n📅 {created_at[:16]}\n🆔 ID ПЛАТЕЖА: {payment_id}"
        else:
            text = f"🆔 #{pid}\n👤 ID: {user_id}\n📦 ТИП: {payment_type}\n{bot_info}\n📅 {created_at[:16]}\n🆔 ID ПЛАТЕЖА: {payment_id}"
        
        buttons = [
            [InlineKeyboardButton(text="✅ ПОДТВЕРДИТЬ", callback_data=f"apppay_{pid}")],
            [InlineKeyboardButton(text="❌ ОТКЛОНИТЬ", callback_data=f"rejpay_{pid}")]
        ]
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        
        try:
            if photo_path and os.path.exists(photo_path):
                await message.answer_photo(FSInputFile(photo_path), caption=text, reply_markup=kb)
            elif photo:
                await message.answer_photo(photo, caption=text, reply_markup=kb)
            else:
                await message.answer(text, reply_markup=kb)
        except Exception as e:
            await message.answer(f"❌ Ошибка: {e}\n\n{text}", reply_markup=kb)
        
        await asyncio.sleep(0.3)

# ==================== АДМИН: ПОДТВЕРЖДЕНИЕ ПЛАТЕЖА ====================

@dp.callback_query(F.data.startswith("apppay_"))
async def approve_payment_cb(callback: types.CallbackQuery):
    payment_id = int(callback.data.split("_")[1])
    info = get_payment_info(payment_id)
    if not info:
        await callback.answer("❌ ЗАПРОС НЕ НАЙДЕН")
        return
    
    user_id, diamonds, payment_type, extra_json, source_bot, photo_path = info
    
    if payment_type == 'diamonds':
        update_diamonds(user_id, diamonds)
        reply_text = f"✅✅✅ ОПЛАТА ПОДТВЕРЖДЕНА! ✅✅✅\n\n💎 ПОЛУЧЕНО: {diamonds}💎\n💰 ТЕКУЩИЙ БАЛАНС: {get_diamonds(user_id)}💎\n\n🎉 СПАСИБО ЗА ПОКУПКУ!"
        
    elif payment_type == 'premium':
        set_premium(user_id, 30)
        link = get_setting('private_channel_link')
        reply_text = f"✅✅✅ ОПЛАТА ПОДТВЕРЖДЕНА! ✅✅✅\n\n👑 VIP СТАТУС АКТИВИРОВАН НА 30 ДНЕЙ!"
        if link:
            reply_text += f"\n🔒 ДОСТУП К ПРИВАТНОМУ КАНАЛУ: {link}"
        reply_text += "\n\n🎉 СПАСИБО ЗА ПОКУПКУ!"
        
    elif payment_type == 'channel':
        link = get_setting('private_channel_link')
        if link:
            reply_text = f"✅✅✅ ОПЛАТА ПОДТВЕРЖДЕНА! ✅✅✅\n\n🔒 ВАМ ОТКРЫТ ДОСТУП В ПРИВАТНЫЙ КАНАЛ:\n👉 {link}\n\n🎉 ПРИЯТНОГО ПРОСМОТРА!"
        else:
            reply_text = "✅✅✅ ОПЛАТА ПОДТВЕРЖДЕНА! ✅✅✅\n\n🔒 ДОСТУП В ПРИВАТНЫЙ КАНАЛ ОДОБРЕН! ССЫЛКА БУДЕТ ПОЗЖЕ."
            
    elif payment_type == 'category':
        extra = json.loads(extra_json) if extra_json else {}
        cat_id = extra.get('cat_id')
        if cat_id and not user_has_product_access(user_id, cat_id):
            grant_product_access(user_id, cat_id)
            videos = get_product_content(cat_id)
            cat_names = {1: "ДЕТСКОЕ", 2: "0-8 ЛЕТ", 3: "10-18 ЛЕТ", 4: "ОБЩИЙ"}
            cat_name = cat_names.get(cat_id, f"ПАК #{cat_id}")
            
            reply_text = f"✅✅✅ ОПЛАТА ПОДТВЕРЖДЕНА! ✅✅✅\n\n📦 ПАК \"{cat_name}\" АКТИВИРОВАН!"
            
            if videos:
                await callback.bot.send_message(user_id, f"📹 ОТПРАВЛЯЮ {len(videos)} ВИДЕО...")
                for v in videos:
                    if os.path.exists(v[0]):
                        try:
                            await callback.bot.send_video(user_id, FSInputFile(v[0]))
                            await asyncio.sleep(0.3)
                        except:
                            pass
                await callback.bot.send_message(user_id, f"✅ ВСЕ {len(videos)} ВИДЕО ОТПРАВЛЕНЫ!")
            else:
                await callback.bot.send_message(user_id, "⚠️ В ПАКЕ ПОКА НЕТ ВИДЕО. ОНИ ПОЯВЯТСЯ ПОЗЖЕ.")
        else:
            reply_text = "✅✅✅ ОПЛАТА ПОДТВЕРЖДЕНА! ✅✅✅"
    else:
        reply_text = "✅✅✅ ОПЛАТА ПОДТВЕРЖДЕНА! ✅✅✅"
    
    try:
        await callback.bot.send_message(user_id, reply_text)
    except:
        pass
    
    approve_payment(payment_id)
    
    if photo_path and os.path.exists(photo_path):
        try:
            os.remove(photo_path)
        except:
            pass
    
    await callback.answer()
    await callback.message.delete()
    await callback.message.answer(f"✅ ЗАПРОС #{payment_id} ПОДТВЕРЖДЕН!")

@dp.callback_query(F.data.startswith("rejpay_"))
async def reject_payment_cb(callback: types.CallbackQuery):
    payment_id = int(callback.data.split("_")[1])
    info = get_payment_info(payment_id)
    if info:
        user_id, diamonds, payment_type, extra_json, source_bot, photo_path = info
        reply_text = "❌ ВАШ ПЛАТЕЖ ОТКЛОНЕН. ПРОВЕРЬТЕ ПРАВИЛЬНОСТЬ ЧЕКА И ОТПРАВЬТЕ СНОВА."
        try:
            await callback.bot.send_message(user_id, reply_text)
        except:
            pass
    
    reject_payment(payment_id)
    await callback.answer()
    await callback.message.delete()
    await callback.message.answer(f"❌ ЗАПРОС #{payment_id} ОТКЛОНЕН")

# ==================== АДМИН: ВЫДАТЬ АЛМАЗЫ ====================

@dp.message(F.text == "💎 Выдать алмазы", lambda m: is_admin(m.from_user.id))
async def give_diamonds_start(message: types.Message, state: FSMContext):
    await message.answer("📝 ВВЕДИТЕ ID ПОЛЬЗОВАТЕЛЯ:", reply_markup=get_cancel_kb())
    await state.set_state(GiveDiamonds.waiting_id)

@dp.message(GiveDiamonds.waiting_id)
async def give_diamonds_id(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    try:
        user_id = int(message.text.strip())
        await state.update_data(give_uid=user_id)
        await message.answer(f"💰 ВВЕДИТЕ КОЛИЧЕСТВО АЛМАЗОВ ДЛЯ {user_id}:", reply_markup=get_cancel_kb())
        await state.set_state(GiveDiamonds.waiting_amount)
    except:
        await message.answer("❌ ВВЕДИТЕ ЧИСЛО (ID ПОЛЬЗОВАТЕЛЯ)!")

@dp.message(GiveDiamonds.waiting_amount)
async def give_diamonds_amount(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    try:
        amount = int(message.text.strip())
        data = await state.get_data()
        user_id = data.get('give_uid')
        update_diamonds(user_id, amount)
        await message.answer(f"✅ +{amount}💎 ПОЛЬЗОВАТЕЛЮ {user_id}", reply_markup=get_admin_kb())
        await message.bot.send_message(user_id, f"💰 АДМИНИСТРАТОР НАЧИСЛИЛ ВАМ +{amount}💎!")
    except:
        await message.answer("❌ ВВЕДИТЕ ЧИСЛО!")
    await state.clear()

# ==================== АДМИН: ВЫДАТЬ PREMIUM ====================

@dp.message(F.text == "⭐ Выдать Premium", lambda m: is_admin(m.from_user.id))
async def give_premium_start(message: types.Message, state: FSMContext):
    await message.answer("📝 ВВЕДИТЕ ID ПОЛЬЗОВАТЕЛЯ:", reply_markup=get_cancel_kb())
    await state.set_state(GivePremium.waiting_id)

@dp.message(GivePremium.waiting_id)
async def give_premium_id(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    try:
        user_id = int(message.text.strip())
        await state.update_data(premium_uid=user_id)
        
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="7 ДНЕЙ", callback_data="prem_days_7"),
             InlineKeyboardButton(text="14 ДНЕЙ", callback_data="prem_days_14")],
            [InlineKeyboardButton(text="30 ДНЕЙ", callback_data="prem_days_30"),
             InlineKeyboardButton(text="90 ДНЕЙ", callback_data="prem_days_90")],
            [InlineKeyboardButton(text="365 ДНЕЙ", callback_data="prem_days_365"),
             InlineKeyboardButton(text="НАВСЕГДА", callback_data="prem_days_0")],
            [InlineKeyboardButton(text="❌ ЗАБРАТЬ PREMIUM", callback_data="prem_remove")],
            [InlineKeyboardButton(text="❌ ОТМЕНА", callback_data="cancel_premium")]
        ])
        await message.answer("⭐ ВЫБЕРИТЕ СРОК PREMIUM:", reply_markup=kb)
        await state.set_state(GivePremium.waiting_days)
    except:
        await message.answer("❌ ВВЕДИТЕ ЧИСЛО (ID ПОЛЬЗОВАТЕЛЯ)!")

@dp.callback_query(F.data.startswith("prem_days_"))
async def give_premium_days(callback: types.CallbackQuery, state: FSMContext):
    days = int(callback.data.split("_")[2])
    data = await state.get_data()
    user_id = data.get('premium_uid')
    
    if days == 0:
        set_premium(user_id, 0)
        await callback.bot.send_message(user_id, "⭐ АДМИНИСТРАТОР ВЫДАЛ ВАМ PREMIUM НАВСЕГДА!")
    else:
        set_premium(user_id, days)
        await callback.bot.send_message(user_id, f"⭐ АДМИНИСТРАТОР ВЫДАЛ ВАМ PREMIUM НА {days} ДНЕЙ!")
    
    await callback.answer(f"✅ PREMIUM ВЫДАН НА {days} ДНЕЙ")
    await callback.message.edit_text(f"✅ PREMIUM ВЫДАН ПОЛЬЗОВАТЕЛЮ {user_id} НА {days} ДНЕЙ")
    await state.clear()

@dp.callback_query(F.data == "prem_remove")
async def give_premium_remove(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    user_id = data.get('premium_uid')
    remove_premium(user_id)
    await callback.bot.send_message(user_id, "❌ АДМИНИСТРАТОР ЗАБРАЛ У ВАС PREMIUM!")
    await callback.answer("✅ PREMIUM ЗАБРАН")
    await callback.message.edit_text(f"✅ PREMIUM ЗАБРАН У ПОЛЬЗОВАТЕЛЯ {user_id}")
    await state.clear()

@dp.callback_query(F.data == "cancel_premium")
async def give_premium_cancel(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer("❌ ОТМЕНЕНО")
    await callback.message.delete()
    await state.clear()
    await admin_panel(callback.message, state)

# ==================== АДМИН: БАН ====================

@dp.message(F.text == "🚫 Бан/Разбан", lambda m: is_admin(m.from_user.id))
async def ban_start(message: types.Message, state: FSMContext):
    await message.answer("📝 ВВЕДИТЕ ID ПОЛЬЗОВАТЕЛЯ:", reply_markup=get_cancel_kb())
    await state.set_state(BanUserState.waiting_id)

@dp.message(BanUserState.waiting_id)
async def ban_id(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    try:
        user_id = int(message.text.strip())
        user = get_user_by_id(user_id)
        if not user:
            await message.answer("❌ ПОЛЬЗОВАТЕЛЬ НЕ НАЙДЕН!")
            await state.clear()
            return
        await state.update_data(ban_uid=user_id)
        if user[4] == 1:
            unban_user(user_id)
            await message.answer(f"✅ ПОЛЬЗОВАТЕЛЬ {user_id} РАЗБАНЕН!", reply_markup=get_admin_kb())
            await message.bot.send_message(user_id, "✅ АДМИНИСТРАТОР СНЯЛ С ВАС БАН!")
            await state.clear()
        else:
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="1 ДЕНЬ", callback_data="ban_days_1"),
                 InlineKeyboardButton(text="3 ДНЯ", callback_data="ban_days_3")],
                [InlineKeyboardButton(text="7 ДНЕЙ", callback_data="ban_days_7"),
                 InlineKeyboardButton(text="30 ДНЕЙ", callback_data="ban_days_30")],
                [InlineKeyboardButton(text="90 ДНЕЙ", callback_data="ban_days_90"),
                 InlineKeyboardButton(text="НАВСЕГДА", callback_data="ban_days_0")],
                [InlineKeyboardButton(text="❌ ОТМЕНА", callback_data="cancel_ban")]
            ])
            await message.answer("📅 ВЫБЕРИТЕ СРОК БАНА:", reply_markup=kb)
            await state.set_state(BanUserState.waiting_days)
    except:
        await message.answer("❌ ВВЕДИТЕ ЧИСЛО (ID ПОЛЬЗОВАТЕЛЯ)!")

@dp.callback_query(F.data.startswith("ban_days_"))
async def ban_days_selected(callback: types.CallbackQuery, state: FSMContext):
    days = int(callback.data.split("_")[2])
    await state.update_data(ban_days=days)
    await callback.answer()
    await callback.message.answer("📝 ВВЕДИТЕ ПРИЧИНУ БАНА:", reply_markup=get_cancel_kb())
    await state.set_state(BanUserState.waiting_reason)

@dp.callback_query(F.data == "cancel_ban")
async def ban_cancel(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer("❌ ОТМЕНЕНО")
    await callback.message.delete()
    await state.clear()
    await admin_panel(callback.message, state)

@dp.message(BanUserState.waiting_reason)
async def ban_reason(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    data = await state.get_data()
    user_id = data['ban_uid']
    days = data['ban_days']
    reason = message.text.strip()
    
    if user_id == message.from_user.id:
        await message.answer("❌ НЕЛЬЗЯ ЗАБАНИТЬ САМОГО СЕБЯ!", reply_markup=get_admin_kb())
        await state.clear()
        return
    
    ban_user(user_id, days, reason)
    duration = "НАВСЕГДА" if days == 0 else f"{days} ДНЕЙ"
    await message.answer(f"✅ ПОЛЬЗОВАТЕЛЬ {user_id} ЗАБАНЕН {duration}!\nПРИЧИНА: {reason}", reply_markup=get_admin_kb())
    await message.bot.send_message(user_id, f"🚫 ВЫ ЗАБАНЕНЫ {duration}!\nПРИЧИНА: {reason}")
    await state.clear()

# ==================== АДМИН: ПРОВЕРИТЬ ЗАДАНИЯ ====================

@dp.message(F.text == "📸 Проверить задания", lambda m: is_admin(m.from_user.id))
async def check_tiktok(message: types.Message):
    tasks = get_pending_tiktok()
    if not tasks:
        return await message.answer("📸 НЕТ ЗАДАНИЙ НА ПРОВЕРКУ")
    
    for task_id, user_id, screenshots, created_at, source_bot in tasks:
        screens = json.loads(screenshots)
        media = MediaGroupBuilder(caption=f"📸 ЗАДАНИЕ #{task_id} | 👤 {user_id} | {created_at[:16]} | 🪞 ИЗ: @{source_bot if source_bot else 'ЭТОГО БОТА'}")
        for fid in screens[:10]:
            media.add_photo(media=fid)
        await message.answer_media_group(media=media.build())
        
        buttons = [
            [InlineKeyboardButton(text=f"✅ ВЫДАТЬ {TIKTOK_REWARD}💎", callback_data=f"apptik_{task_id}_{user_id}")],
            [InlineKeyboardButton(text="❌ ОТКЛОНИТЬ", callback_data=f"rejtik_{task_id}")]
        ]
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        await message.answer(f"📌 ЗАДАНИЕ #{task_id} | ИЗ {source_bot if source_bot else 'ЭТОГО БОТА'}", reply_markup=kb)

@dp.callback_query(F.data.startswith("apptik_"))
async def approve_tiktok_cb(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    task_id = int(parts[1])
    user_id = int(parts[2])
    
    approve_tiktok(task_id, user_id)
    await callback.answer()
    await callback.message.edit_text(f"✅ ЗАДАНИЕ #{task_id} ОДОБРЕНО! ПОЛЬЗОВАТЕЛЬ ПОЛУЧИЛ {TIKTOK_REWARD}💎")
    await callback.bot.send_message(user_id, f"✅ ВАШЕ TIKTOK ЗАДАНИЕ ОДОБРЕНО!\n💰 ВАМ НАЧИСЛЕНО +{TIKTOK_REWARD}💎!")

@dp.callback_query(F.data.startswith("rejtik_"))
async def reject_tiktok_cb(callback: types.CallbackQuery):
    task_id = int(callback.data.split("_")[1])
    reject_tiktok(task_id)
    await callback.answer()
    await callback.message.edit_text(f"❌ ЗАДАНИЕ #{task_id} ОТКЛОНЕНО")

# ==================== АДМИН: ВСЕ ЗЕРКАЛА ====================

@dp.message(F.text == "🪞 Все зеркала", lambda m: is_admin(m.from_user.id))
async def all_mirrors_admin(message: types.Message):
    mirrors = get_mirrors()
    if not mirrors:
        return await message.answer("🪞 НЕТ ЗЕРКАЛ")
    
    text = "🪞 ВСЕ ЗЕРКАЛА В СИСТЕМЕ:\n\n"
    buttons = []
    for mid, username, token, owner_id, depth in mirrors:
        status = "🟢 РАБОТАЕТ" if is_mirror_running(username) else "🔴 НЕ РАБОТАЕТ"
        text += f"{status} @{username} | ВЛАДЕЛЕЦ: {owner_id} | ГЛУБИНА: {depth}\n"
        buttons.append([InlineKeyboardButton(text=f"🔄 ПЕРЕЗАПУСТИТЬ @{username}", callback_data=f"admin_restart_{mid}_{username}")])
        buttons.append([InlineKeyboardButton(text=f"🗑️ УДАЛИТЬ @{username}", callback_data=f"admin_del_{mid}_{username}")])
    
    if buttons:
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        await message.answer(text, reply_markup=kb)
    else:
        await message.answer(text)

@dp.callback_query(F.data.startswith("admin_restart_"))
async def admin_restart_mirror(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    mid = int(parts[2])
    username = parts[3]
    
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT bot_token, mirror_depth FROM mirrors WHERE id = ?", (mid,))
    row = c.fetchone()
    conn.close()
    
    if row and row[0] != BOT_TOKEN:
        success = await start_mirror_process(row[0], username, row[1])
        if success:
            await callback.answer(f"🔄 ЗЕРКАЛО @{username} ПЕРЕЗАПУЩЕНО!")
        else:
            await callback.answer(f"❌ ОШИБКА ПЕРЕЗАПУСКА @{username}!")
    else:
        await callback.answer("❌ ЗЕРКАЛО НЕ НАЙДЕНО!")
    
    await callback.message.delete()
    await all_mirrors_admin(callback.message)

@dp.callback_query(F.data.startswith("admin_del_"))
async def admin_delete_mirror(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    mid = int(parts[2])
    username = parts[3]
    
    await stop_mirror(username)
    shutil.rmtree(f'{MIRRORS_DIR}/{username}', ignore_errors=True)
    delete_mirror(mid)
    
    await callback.answer(f"🗑️ ЗЕРКАЛО @{username} УДАЛЕНО!")
    await callback.message.delete()
    await all_mirrors_admin(callback.message)

# ==================== АДМИН: ПРИВАТНЫЙ КАНАЛ ====================

@dp.message(F.text == "🔒 Приватный канал (админ)", lambda m: is_admin(m.from_user.id))
async def private_channel_admin(message: types.Message):
    price = get_setting('private_channel_price', as_int=True) or 299
    link = get_setting('private_channel_link') or 'НЕ УСТАНОВЛЕНА'
    
    buttons = [
        [InlineKeyboardButton(text="💰 ИЗМЕНИТЬ ЦЕНУ", callback_data="ch_price")],
        [InlineKeyboardButton(text="🔗 ИЗМЕНИТЬ ССЫЛКУ", callback_data="ch_link")],
        [InlineKeyboardButton(text="📋 ЗАПРОСЫ НА ДОСТУП", callback_data="ch_requests")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer(f"🔒 ПРИВАТНЫЙ КАНАЛ\n💰 ЦЕНА: {price}₽\n🔗 ССЫЛКА: {link}", reply_markup=kb)

@dp.callback_query(F.data == "ch_price")
async def change_channel_price(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    await callback.message.answer("💰 ВВЕДИТЕ НОВУЮ ЦЕНУ В РУБЛЯХ:", reply_markup=get_cancel_kb())
    await state.set_state(PrivateChannelPrice.waiting)

@dp.message(PrivateChannelPrice.waiting)
async def save_channel_price(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    try:
        price = int(message.text.strip())
        set_setting('private_channel_price', str(price))
        await message.answer(f"✅ ЦЕНА УСТАНОВЛЕНА: {price}₽", reply_markup=get_admin_kb())
    except:
        await message.answer("❌ ВВЕДИТЕ ЧИСЛО!")
    await state.clear()

@dp.callback_query(F.data == "ch_link")
async def change_channel_link(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    await callback.message.answer("🔗 ВВЕДИТЕ НОВУЮ ССЫЛКУ НА КАНАЛ:", reply_markup=get_cancel_kb())
    await state.set_state(PrivateChannelLink.waiting)

@dp.message(PrivateChannelLink.waiting)
async def save_channel_link(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    set_setting('private_channel_link', message.text.strip())
    await message.answer("✅ ССЫЛКА СОХРАНЕНА!", reply_markup=get_admin_kb())
    await state.clear()

@dp.callback_query(F.data == "ch_requests")
async def channel_requests_list(callback: types.CallbackQuery):
    requests = get_channel_requests()
    if not requests:
        await callback.answer("НЕТ ЗАПРОСОВ НА ДОСТУП!")
        return
    
    for rid, user_id, created_at, source_bot in requests:
        text = f"📨 ЗАПРОС #{rid}\n👤 ПОЛЬЗОВАТЕЛЬ: {user_id}\n📅 {created_at[:16]}\n🪞 ИЗ: {source_bot if source_bot else 'ЭТОГО БОТА'}"
        buttons = [[InlineKeyboardButton(text="✅ ВЫДАТЬ ДОСТУП", callback_data=f"appch_{rid}_{user_id}")]]
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        await callback.message.answer(text, reply_markup=kb)
        await asyncio.sleep(0.3)

@dp.callback_query(F.data.startswith("appch_"))
async def approve_channel_request_cb(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    rid = int(parts[1])
    user_id = int(parts[2])
    
    approve_channel_request(rid)
    link = get_setting('private_channel_link')
    await callback.answer()
    await callback.message.edit_text(f"✅ ЗАПРОС #{rid} ОДОБРЕН! ПОЛЬЗОВАТЕЛЬ ПОЛУЧИТ ССЫЛКУ.")
    await callback.bot.send_message(user_id, f"✅ ВАШ ЗАПРОС НА ДОСТУП В ПРИВАТНЫЙ КАНАЛ ОДОБРЕН!\n🔗 {link}")

# ==================== АДМИН: ПОИСК ПОЛЬЗОВАТЕЛЯ ====================

@dp.message(F.text == "🔍 Поиск пользователя", lambda m: is_admin(m.from_user.id))
async def search_user_start(message: types.Message, state: FSMContext):
    await message.answer("🔍 ВВЕДИТЕ ID ИЛИ @USERNAME:", reply_markup=get_cancel_kb())
    await state.set_state(SearchUser.waiting)

@dp.message(SearchUser.waiting)
async def search_user_process(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    
    users = search_users(message.text.strip())
    if not users:
        return await message.answer("❌ ПОЛЬЗОВАТЕЛЬ НЕ НАЙДЕН")
    
    for user_id, username, display_name, diamonds, banned, premium in users:
        name = display_name or username or str(user_id)
        status = (f"👤 {name}\n"
                  f"🆔 ID: {user_id}\n"
                  f"💎 АЛМАЗЫ: {diamonds}\n"
                  f"⭐ PREMIUM: {'✅ ДА' if premium else '❌ НЕТ'}\n"
                  f"🚫 БАН: {'✅ ДА' if banned else '❌ НЕТ'}")
        
        buttons = [
            [InlineKeyboardButton(text="🔒 ЗАБАНИТЬ" if not banned else "🔓 РАЗБАНИТЬ", callback_data=f"userban_{user_id}")],
            [InlineKeyboardButton(text="💎 ВЫДАТЬ АЛМАЗЫ", callback_data=f"userdiam_{user_id}")],
            [InlineKeyboardButton(text="⭐ PREMIUM" if not premium else "⭐ ЗАБРАТЬ PREMIUM", callback_data=f"userprem_{user_id}")],
            [InlineKeyboardButton(text="💬 НАПИСАТЬ", callback_data=f"admin_msg_{user_id}")]
        ]
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        await message.answer(status, reply_markup=kb)
    
    await state.clear()

@dp.callback_query(F.data.startswith("admin_msg_"))
async def admin_message_user(callback: types.CallbackQuery, state: FSMContext):
    user_id = int(callback.data.split("_")[2])
    await state.update_data(msg_uid=user_id)
    await callback.answer()
    await callback.message.answer(f"📝 ВВЕДИТЕ СООБЩЕНИЕ ДЛЯ ПОЛЬЗОВАТЕЛЯ {user_id}:", reply_markup=get_cancel_kb())
    await state.set_state(AdminMessage.waiting)

@dp.message(AdminMessage.waiting)
async def send_message_to_user(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    
    data = await state.get_data()
    user_id = data.get('msg_uid')
    
    try:
        await message.bot.send_message(user_id, f"📨 *СООБЩЕНИЕ ОТ АДМИНИСТРАТОРА:*\n\n{message.text}", parse_mode="Markdown")
        await message.answer(f"✅ СООБЩЕНИЕ ОТПРАВЛЕНО ПОЛЬЗОВАТЕЛЮ {user_id}", reply_markup=get_admin_kb())
    except Exception as e:
        if "blocked" in str(e):
            await message.answer(f"⚠️ ПОЛЬЗОВАТЕЛЬ {user_id} ЗАБЛОКИРОВАЛ БОТА!", reply_markup=get_admin_kb())
        else:
            await message.answer(f"❌ ОШИБКА: {e}")
    
    await state.clear()

@dp.callback_query(F.data.startswith("userban_"))
async def user_ban_cb(callback: types.CallbackQuery):
    user_id = int(callback.data.split("_")[1])
    
    if user_id == callback.from_user.id:
        await callback.answer("❌ НЕЛЬЗЯ ЗАБАНИТЬ САМОГО СЕБЯ!", show_alert=True)
        return
    
    if is_banned(user_id):
        unban_user(user_id)
        await callback.answer("✅ ПОЛЬЗОВАТЕЛЬ РАЗБАНЕН")
        await callback.message.edit_text(f"✅ ПОЛЬЗОВАТЕЛЬ {user_id} РАЗБАНЕН")
        await callback.bot.send_message(user_id, "✅ АДМИНИСТРАТОР СНЯЛ С ВАС БАН!")
    else:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="1 ДЕНЬ", callback_data=f"ban_{user_id}_1"),
             InlineKeyboardButton(text="3 ДНЯ", callback_data=f"ban_{user_id}_3")],
            [InlineKeyboardButton(text="7 ДНЕЙ", callback_data=f"ban_{user_id}_7"),
             InlineKeyboardButton(text="30 ДНЕЙ", callback_data=f"ban_{user_id}_30")],
            [InlineKeyboardButton(text="90 ДНЕЙ", callback_data=f"ban_{user_id}_90"),
             InlineKeyboardButton(text="НАВСЕГДА", callback_data=f"ban_{user_id}_0")],
            [InlineKeyboardButton(text="❌ ОТМЕНА", callback_data="cancel_user_ban")]
        ])
        await callback.message.answer(f"📅 ВЫБЕРИТЕ СРОК БАНА ДЛЯ {user_id}:", reply_markup=kb)

@dp.callback_query(F.data.regexp(r'^ban_\d+_\d+$'))
async def user_ban_days(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    user_id = int(parts[1])
    days = int(parts[2])
    
    ban_user(user_id, days, "Нарушение правил")
    duration = "НАВСЕГДА" if days == 0 else f"{days} ДНЕЙ"
    await callback.answer(f"🚫 ПОЛЬЗОВАТЕЛЬ ЗАБАНЕН НА {duration}")
    await callback.message.edit_text(f"🚫 ПОЛЬЗОВАТЕЛЬ {user_id} ЗАБАНЕН НА {duration}")
    await callback.bot.send_message(user_id, f"🚫 АДМИНИСТРАТОР ЗАБАНИЛ ВАС НА {duration}!")

@dp.callback_query(F.data == "cancel_user_ban")
async def cancel_user_ban(callback: types.CallbackQuery):
    await callback.answer("❌ ОТМЕНЕНО")
    await callback.message.delete()

@dp.callback_query(F.data.startswith("userdiam_"))
async def user_diam_cb(callback: types.CallbackQuery, state: FSMContext):
    user_id = int(callback.data.split("_")[1])
    await state.update_data(give_uid=user_id)
    await callback.answer()
    await callback.message.answer(f"💰 ВВЕДИТЕ КОЛИЧЕСТВО АЛМАЗОВ ДЛЯ ПОЛЬЗОВАТЕЛЯ {user_id}:", reply_markup=get_cancel_kb())
    await state.set_state(GiveDiamonds.waiting_amount)

@dp.callback_query(F.data.startswith("userprem_"))
async def user_prem_cb(callback: types.CallbackQuery, state: FSMContext):
    user_id = int(callback.data.split("_")[1])
    await state.update_data(premium_uid=user_id)
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="7 ДНЕЙ", callback_data=f"prem_{user_id}_7"),
         InlineKeyboardButton(text="14 ДНЕЙ", callback_data=f"prem_{user_id}_14")],
        [InlineKeyboardButton(text="30 ДНЕЙ", callback_data=f"prem_{user_id}_30"),
         InlineKeyboardButton(text="90 ДНЕЙ", callback_data=f"prem_{user_id}_90")],
        [InlineKeyboardButton(text="365 ДНЕЙ", callback_data=f"prem_{user_id}_365"),
         InlineKeyboardButton(text="НАВСЕГДА", callback_data=f"prem_{user_id}_0")],
        [InlineKeyboardButton(text="❌ ЗАБРАТЬ PREMIUM", callback_data=f"prem_remove_{user_id}")],
        [InlineKeyboardButton(text="❌ ОТМЕНА", callback_data="cancel_user_prem")]
    ])
    await callback.message.answer(f"⭐ ВЫБЕРИТЕ СРОК PREMIUM ДЛЯ {user_id}:", reply_markup=kb)

@dp.callback_query(F.data.startswith("prem_") and F.data.count("_") == 2)
async def user_prem_days(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    user_id = int(parts[1])
    days = int(parts[2])
    
    if days == 0:
        set_premium(user_id, 0)
        await callback.bot.send_message(user_id, "⭐ АДМИНИСТРАТОР ВЫДАЛ ВАМ PREMIUM НАВСЕГДА!")
    else:
        set_premium(user_id, days)
        await callback.bot.send_message(user_id, f"⭐ АДМИНИСТРАТОР ВЫДАЛ ВАМ PREMIUM НА {days} ДНЕЙ!")
    
    await callback.answer(f"✅ PREMIUM ВЫДАН НА {days} ДНЕЙ")
    await callback.message.edit_text(f"✅ PREMIUM ВЫДАН ПОЛЬЗОВАТЕЛЮ {user_id} НА {days} ДНЕЙ")

@dp.callback_query(F.data.startswith("prem_remove_"))
async def user_prem_remove(callback: types.CallbackQuery):
    user_id = int(callback.data.split("_")[2])
    remove_premium(user_id)
    await callback.bot.send_message(user_id, "❌ АДМИНИСТРАТОР ЗАБРАЛ У ВАС PREMIUM!")
    await callback.answer("✅ PREMIUM ЗАБРАН")
    await callback.message.edit_text(f"✅ PREMIUM ЗАБРАН У ПОЛЬЗОВАТЕЛЯ {user_id}")

@dp.callback_query(F.data == "cancel_user_prem")
async def cancel_user_prem(callback: types.CallbackQuery):
    await callback.answer("❌ ОТМЕНЕНО")
    await callback.message.delete()

# ==================== АДМИН: СТАТИСТИКА ====================

@dp.message(F.text == "📊 Статистика", lambda m: is_admin(m.from_user.id))
async def stats_admin(message: types.Message):
    conn = get_db()
    c = conn.cursor()
    
    total_users = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    banned_users = c.execute("SELECT COUNT(*) FROM users WHERE is_banned = 1").fetchone()[0]
    premium_users = c.execute("SELECT COUNT(*) FROM users WHERE is_premium = 1").fetchone()[0]
    videos = c.execute("SELECT COUNT(*) FROM content WHERE type = 'video' AND is_vip = 0").fetchone()[0]
    vip_videos = c.execute("SELECT COUNT(*) FROM content WHERE type = 'video' AND is_vip = 1").fetchone()[0]
    photos = c.execute("SELECT COUNT(*) FROM content WHERE type = 'photo' AND is_vip = 0").fetchone()[0]
    vip_photos = c.execute("SELECT COUNT(*) FROM content WHERE type = 'photo' AND is_vip = 1").fetchone()[0]
    mirrors = c.execute("SELECT COUNT(*) FROM mirrors").fetchone()[0]
    payments = c.execute("SELECT COUNT(*) FROM pending_payments WHERE status = 'pending'").fetchone()[0]
    tasks = c.execute("SELECT COUNT(*) FROM screenshot_tasks WHERE status = 'pending'").fetchone()[0]
    support = c.execute("SELECT COUNT(*) FROM support_messages WHERE is_read = 0").fetchone()[0]
    conn.close()
    
    text = (f"📊 СТАТИСТИКА БОТА @{await get_bot_username()}\n\n"
            f"👥 ПОЛЬЗОВАТЕЛИ:\n"
            f"• ВСЕГО: {total_users}\n"
            f"• ЗАБАНЕНЫ: {banned_users}\n"
            f"• PREMIUM: {premium_users}\n\n"
            f"📹 КОНТЕНТ:\n"
            f"• ВИДЕО: {videos}\n"
            f"• VIP ВИДЕО: {vip_videos}\n"
            f"• ФОТО: {photos}\n"
            f"• VIP ФОТО: {vip_photos}\n\n"
            f"🪞 ЗЕРКАЛ: {mirrors}\n"
            f"💰 ЗАПРОСОВ НА ОПЛАТУ: {payments}\n"
            f"📸 ЗАДАНИЙ TIKTOK: {tasks}\n"
            f"📨 СООБЩЕНИЙ В ПОДДЕРЖКУ: {support}")
    
    await message.answer(text)

# ==================== АДМИН: ПРОМОКОДЫ ====================

@dp.message(F.text == "🎁 Промокоды (админ)", lambda m: is_admin(m.from_user.id))
async def promo_admin(message: types.Message):
    buttons = [[InlineKeyboardButton(text="➕ СОЗДАТЬ НОВЫЙ ПРОМОКОД", callback_data="create_promo")]]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer("🎁 УПРАВЛЕНИЕ ПРОМОКОДАМИ", reply_markup=kb)

@dp.callback_query(F.data == "create_promo")
async def create_promo_start(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    await callback.message.answer("📝 ВВЕДИТЕ КОД ПРОМОКОДА:", reply_markup=get_cancel_kb())
    await state.set_state(CreatePromo.code)

@dp.message(CreatePromo.code)
async def promo_code(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    await state.update_data(code=message.text.strip().upper())
    await message.answer("💰 ВВЕДИТЕ КОЛИЧЕСТВО АЛМАЗОВ:")
    await state.set_state(CreatePromo.diamonds)

@dp.message(CreatePromo.diamonds)
async def promo_diamonds(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    try:
        await state.update_data(diamonds=int(message.text.strip()))
        await message.answer("📊 ВВЕДИТЕ КОЛИЧЕСТВО АКТИВАЦИЙ:")
        await state.set_state(CreatePromo.uses)
    except:
        await message.answer("❌ ВВЕДИТЕ ЧИСЛО!")

@dp.message(CreatePromo.uses)
async def promo_uses(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    try:
        await state.update_data(uses=int(message.text.strip()))
        await message.answer("📅 ВВЕДИТЕ СРОК ДЕЙСТВИЯ (ДНЕЙ, 0 = БЕССРОЧНО):")
        await state.set_state(CreatePromo.days)
    except:
        await message.answer("❌ ВВЕДИТЕ ЧИСЛО!")

@dp.message(CreatePromo.days)
async def promo_days(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    try:
        days = int(message.text.strip())
        data = await state.get_data()
        expires = (datetime.now() + timedelta(days=days)).isoformat() if days > 0 else None
        add_promo(data['code'], data['diamonds'], data['uses'], expires)
        await message.answer(f"✅ ПРОМОКОД {data['code']} СОЗДАН!\n💎 {data['diamonds']} АЛМАЗОВ\n📊 {data['uses']} АКТИВАЦИЙ", reply_markup=get_admin_kb())
        await state.clear()
    except:
        await message.answer("❌ ВВЕДИТЕ ЧИСЛО!")

# ==================== АДМИН: СМЕНИТЬ МЕДИА ====================

@dp.message(F.text == "🖼️ Сменить медиа", lambda m: is_admin(m.from_user.id))
async def change_media_menu(message: types.Message):
    buttons = []
    for section in ['welcome', 'buy', 'vip', 'profile', 'support']:
        photo_path = get_setting(f'photo_{section}')
        video_path = get_setting(f'video_{section}')
        photo_status = "✅" if photo_path and os.path.exists(photo_path) else "❌"
        video_status = "✅" if video_path and os.path.exists(video_path) else "❌"
        buttons.append([InlineKeyboardButton(text=f"📸 ФОТО {section} {photo_status}", callback_data=f"media_photo_{section}")])
        buttons.append([InlineKeyboardButton(text=f"🎥 ВИДЕО {section} {video_status}", callback_data=f"media_video_{section}")])
    
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer("🖼️ СМЕНА МЕДИА\n✅ - УСТАНОВЛЕНО, ❌ - НЕТ", reply_markup=kb)

@dp.callback_query(F.data.startswith("media_"))
async def media_type_selected(callback: types.CallbackQuery, state: FSMContext):
    parts = callback.data.split("_")
    if len(parts) < 3:
        await callback.answer("❌ Ошибка формата")
        return
    media_type = parts[1]
    section = parts[2]
    
    await state.update_data(media_type=media_type, section=section)
    await state.set_state(ChangeMedia.waiting)
    
    await callback.answer()
    await callback.message.answer(
        f"📤 ОТПРАВЬТЕ {media_type.upper()} ДЛЯ РАЗДЕЛА '{section}':\n\n"
        f"Просто отправьте фото или видео\n\n❌ Отмена - отменить",
        reply_markup=get_cancel_kb()
    )

@dp.message(ChangeMedia.waiting, F.video | F.photo)
async def media_received(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    
    data = await state.get_data()
    media_type = data.get('media_type')
    section = data.get('section')
    
    if not media_type or not section:
        await message.answer("❌ ОШИБКА: попробуйте заново", reply_markup=get_admin_kb())
        await state.clear()
        return
    
    old_key = f'{media_type}_{section}'
    old_path = get_setting(old_key)
    if old_path and os.path.exists(old_path):
        try:
            os.remove(old_path)
        except:
            pass
    
    file_id = message.video.file_id if message.video else message.photo[-1].file_id
    path = await download_media(file_id, media_type, menu_key=f"{media_type}_{section}")
    set_setting(old_key, path)
    
    await state.clear()
    await message.answer(f"✅ МЕДИА ДЛЯ РАЗДЕЛА '{section}' СОХРАНЕНО!", reply_markup=get_admin_kb())

@dp.message(ChangeMedia.waiting)
async def media_invalid(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
    else:
        await message.answer("❌ ОТПРАВЬТЕ ФОТО ИЛИ ВИДЕО!")

# ==================== АДМИН: ИЗМЕНИТЬ ЦЕНЫ ====================

@dp.message(F.text == "💰 Изменить цены", lambda m: is_admin(m.from_user.id))
async def change_prices_menu(message: types.Message, state: FSMContext):
    buttons = [
        [InlineKeyboardButton(text=f"10💎 - {get_setting('price_10')}₽", callback_data="price_10")],
        [InlineKeyboardButton(text=f"20💎 - {get_setting('price_20')}₽", callback_data="price_20")],
        [InlineKeyboardButton(text=f"30💎 - {get_setting('price_30')}₽", callback_data="price_30")],
        [InlineKeyboardButton(text=f"40💎 - {get_setting('price_40')}₽", callback_data="price_40")],
        [InlineKeyboardButton(text=f"50💎 - {get_setting('price_50')}₽", callback_data="price_50")],
        [InlineKeyboardButton(text=f"100💎 - {get_setting('price_100')}₽", callback_data="price_100")],
        [InlineKeyboardButton(text=f"⭐ PREMIUM - {get_setting('premium_price')}₽", callback_data="price_premium")],
        [InlineKeyboardButton(text=f"🔒 ПРИВАТНЫЙ КАНАЛ - {get_setting('private_channel_price')}₽", callback_data="price_channel")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer("💰 ВЫБЕРИТЕ ПОЗИЦИЮ ДЛЯ ИЗМЕНЕНИЯ ЦЕНЫ:", reply_markup=kb)
    await state.set_state(ChangePrice.ptype)

@dp.callback_query(ChangePrice.ptype, F.data.startswith("price_"))
async def price_type_selected(callback: types.CallbackQuery, state: FSMContext):
    await state.update_data(price_type=callback.data)
    await callback.answer()
    await callback.message.answer("📝 ВВЕДИТЕ НОВУЮ ЦЕНУ В РУБЛЯХ:", reply_markup=get_cancel_kb())
    await state.set_state(ChangePrice.val)

@dp.message(ChangePrice.val)
async def price_value_save(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    try:
        value = int(message.text.strip())
        data = await state.get_data()
        set_setting(data['price_type'], str(value))
        await message.answer(f"✅ ЦЕНА ОБНОВЛЕНА: {value}₽", reply_markup=get_admin_kb())
    except:
        await message.answer("❌ ВВЕДИТЕ ЧИСЛО!")
    await state.clear()

# ==================== АДМИН: РЕКВИЗИТЫ ====================

@dp.message(F.text == "💳 Реквизиты", lambda m: is_admin(m.from_user.id))
async def card_menu(message: types.Message, state: FSMContext):
    await message.answer(f"💳 ТЕКУЩИЕ РЕКВИЗИТЫ:\n\nКАРТА: {get_setting('card_number')}\nВЛАДЕЛЕЦ: {get_setting('card_holder')}\n\nВВЕДИТЕ НОВЫЙ НОМЕР КАРТЫ:", reply_markup=get_cancel_kb())
    await state.set_state(ChangeCard.num)

@dp.message(ChangeCard.num)
async def card_num(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    await state.update_data(card_num=message.text.strip())
    await message.answer("ВВЕДИТЕ ИМЯ ВЛАДЕЛЬЦА КАРТЫ:")
    await state.set_state(ChangeCard.holder)

@dp.message(ChangeCard.holder)
async def card_holder(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    data = await state.get_data()
    set_setting('card_number', data['card_num'])
    set_setting('card_holder', message.text.strip())
    await message.answer("✅ РЕКВИЗИТЫ ДЛЯ ОПЛАТЫ ОБНОВЛЕНЫ!", reply_markup=get_admin_kb())
    await state.clear()

# ==================== АДМИН: ВСЕ ПОЛЬЗОВАТЕЛИ ====================

@dp.message(F.text == "👥 Все пользователи", lambda m: is_admin(m.from_user.id))
async def all_users_admin(message: types.Message):
    users = get_all_users()
    if not users:
        return await message.answer("👥 НЕТ ПОЛЬЗОВАТЕЛЕЙ")
    
    for user_id, username, display_name, diamonds, banned in users[:20]:
        name = display_name or username or str(user_id)
        status = "🚫" if banned else "✅"
        
        text = f"{status} {name} | 💎{diamonds} | ID: {user_id}"
        
        buttons = [
            [
                InlineKeyboardButton(text="💎", callback_data=f"userdiam_{user_id}"),
                InlineKeyboardButton(text="🚫", callback_data=f"userban_{user_id}"),
                InlineKeyboardButton(text="👑", callback_data=f"userprem_{user_id}")
            ],
            [
                InlineKeyboardButton(text="💬 НАПИСАТЬ", callback_data=f"admin_msg_{user_id}")
            ]
        ]
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        await message.answer(text, reply_markup=kb)
        await asyncio.sleep(0.1)

# ==================== АДМИН: СООБЩЕНИЯ ====================

@dp.message(F.text == "📩 Сообщения", lambda m: is_admin(m.from_user.id))
async def support_messages_admin(message: types.Message):
    messages = get_unread_support_messages()
    if not messages:
        return await message.answer("📩 НЕТ НОВЫХ СООБЩЕНИЙ")
    
    for msg_id, user_id, msg_text, created_at, source_bot, is_appeal in messages:
        appeal_tag = "👨‍⚖️ [АППЕЛЯЦИЯ] " if is_appeal else ""
        text = f"📨 {appeal_tag}ОТ ПОЛЬЗОВАТЕЛЯ: {user_id}\n🪞 ИЗ: {source_bot if source_bot else 'ЭТОГО БОТА'}\n📅 {created_at[:16]}\n\n{msg_text}"
        buttons = [[InlineKeyboardButton(text="✅ ОТВЕТИТЬ", callback_data=f"reply_msg_{user_id}_{msg_id}")]]
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        await message.answer(text, reply_markup=kb)
        await asyncio.sleep(0.3)

@dp.callback_query(F.data.startswith("reply_msg_"))
async def reply_to_user(callback: types.CallbackQuery, state: FSMContext):
    parts = callback.data.split("_")
    user_id = int(parts[2])
    msg_id = int(parts[3])
    await state.update_data(reply_uid=user_id, reply_mid=msg_id)
    await callback.answer()
    await callback.message.answer(f"📝 ВВЕДИТЕ ОТВЕТ ДЛЯ ПОЛЬЗОВАТЕЛЯ {user_id}:", reply_markup=get_cancel_kb())
    await state.set_state(AdminReply.waiting_reply)

@dp.message(AdminReply.waiting_reply)
async def send_reply(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    
    data = await state.get_data()
    user_id = data.get('reply_uid')
    msg_id = data.get('reply_mid')
    
    if user_id:
        try:
            await message.bot.send_message(user_id, f"📨 *ОТВЕТ ОТ ПОДДЕРЖКИ:*\n\n{message.text}", parse_mode="Markdown")
            mark_support_read(msg_id)
            await message.answer(f"✅ ОТВЕТ ОТПРАВЛЕН ПОЛЬЗОВАТЕЛЮ {user_id}", reply_markup=get_admin_kb())
        except Exception as e:
            if "blocked" in str(e):
                await message.answer(f"⚠️ ПОЛЬЗОВАТЕЛЬ {user_id} ЗАБЛОКИРОВАЛ БОТА!", reply_markup=get_admin_kb())
            else:
                await message.answer(f"❌ ОШИБКА: {e}")
    
    await state.clear()

# ==================== АДМИН: УПРАВЛЕНИЕ МАГАЗИНОМ (ИСПРАВЛЕНО) ====================

@dp.message(F.text == "🛒 Управление магазином", lambda m: is_admin(m.from_user.id))
async def admin_shop_menu(message: types.Message):
    buttons = [
        [InlineKeyboardButton(text="📦 ЗАГРУЗИТЬ ВИДЕО В ПАК", callback_data="shop_add_video")],
        [InlineKeyboardButton(text="💰 УСТАНОВИТЬ ЦЕНЫ", callback_data="shop_set_prices")],
        [InlineKeyboardButton(text="📋 ЗАПРОСЫ НА ПОКУПКУ", callback_data="shop_requests")],
        [InlineKeyboardButton(text="🗑️ ОЧИСТИТЬ ПАК", callback_data="shop_clear")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer("🛒 УПРАВЛЕНИЕ МАГАЗИНОМ\n\n📦 ДОСТУПНЫЕ ПАКИ:\n1 - 🍼 ДЕТСКОЕ\n2 - ♥️ 0-8 ЛЕТ\n3 - 🔞 10-18 ЛЕТ\n4 - 🌟 ОБЩИЙ ПАК", reply_markup=kb)

@dp.callback_query(F.data == "shop_add_video")
async def shop_add_video_start(callback: types.CallbackQuery, state: FSMContext):
    buttons = [
        [InlineKeyboardButton(text="🍼 ПАК №1 - ДЕТСКОЕ", callback_data="shop_pack_1")],
        [InlineKeyboardButton(text="♥️ ПАК №2 - 0-8 ЛЕТ", callback_data="shop_pack_2")],
        [InlineKeyboardButton(text="🔞 ПАК №3 - 10-18 ЛЕТ", callback_data="shop_pack_3")],
        [InlineKeyboardButton(text="🌟 ПАК №4 - ОБЩИЙ", callback_data="shop_pack_4")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await callback.answer()
    await callback.message.answer("📦 ВЫБЕРИТЕ ПАК ДЛЯ ЗАГРУЗКИ ВИДЕО:", reply_markup=kb)
    await state.set_state(AddProductContent.waiting_product)

@dp.callback_query(F.data.startswith("shop_pack_"))
async def shop_select_pack(callback: types.CallbackQuery, state: FSMContext):
    product_id = int(callback.data.split("_")[2])
    await state.update_data(product_id=product_id)
    await callback.answer()
    await callback.message.answer("📹 ОТПРАВЬТЕ ВИДЕО (МОЖНО НЕСКОЛЬКО ПОДРЯД):\n\nПросто отправьте видео, оно добавится в пак.", reply_markup=get_cancel_kb())
    await state.set_state(AddProductContent.waiting_file)

@dp.message(AddProductContent.waiting_file, F.video)
async def shop_add_video_file(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    
    data = await state.get_data()
    product_id = data.get('product_id')
    
    if not product_id:
        await message.answer("❌ ОШИБКА: выберите пак заново!", reply_markup=get_admin_kb())
        await state.clear()
        return
    
    file_id = message.video.file_id
    path = await download_media(file_id, 'video', product_id=product_id)
    add_product_content(product_id, path)
    
    videos = get_product_content(product_id)
    total = len(videos)
    
    await message.answer(
        f"✅ ВИДЕО ДОБАВЛЕНО В ПАК #{product_id}!\n"
        f"📹 ВСЕГО ВИДЕО В ПАКЕ: {total}\n\n"
        f"📌 МОЖЕТЕ ОТПРАВИТЬ ЕЩЕ ИЛИ НАЖМИТЕ ❌ ОТМЕНА",
        reply_markup=get_cancel_kb()
    )

@dp.message(AddProductContent.waiting_file)
async def shop_add_video_invalid(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
    else:
        await message.answer("❌ ОТПРАВЬТЕ ВИДЕО!")

@dp.callback_query(F.data == "shop_set_prices")
async def shop_set_prices_start(callback: types.CallbackQuery, state: FSMContext):
    buttons = [
        [InlineKeyboardButton(text="🍼 ПАК №1 - ДЕТСКОЕ", callback_data="price_pack_1")],
        [InlineKeyboardButton(text="♥️ ПАК №2 - 0-8 ЛЕТ", callback_data="price_pack_2")],
        [InlineKeyboardButton(text="🔞 ПАК №3 - 10-18 ЛЕТ", callback_data="price_pack_3")],
        [InlineKeyboardButton(text="🌟 ПАК №4 - ОБЩИЙ", callback_data="price_pack_4")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await callback.answer()
    await callback.message.answer("💰 ВЫБЕРИТЕ ПАК ДЛЯ УСТАНОВКИ ЦЕН:", reply_markup=kb)
    await state.set_state(SetProductPrice.waiting_product)

@dp.callback_query(F.data.startswith("price_pack_"))
async def shop_set_price_pack(callback: types.CallbackQuery, state: FSMContext):
    product_id = int(callback.data.split("_")[2])
    await state.update_data(product_id=product_id)
    await callback.answer()
    await callback.message.answer("💰 ВВЕДИТЕ ЦЕНУ В РУБЛЯХ (0 = БЕСПЛАТНО):", reply_markup=get_cancel_kb())
    await state.set_state(SetProductPrice.waiting_rub)

@dp.message(SetProductPrice.waiting_rub)
async def shop_set_price_rub(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    try:
        rub = int(message.text.strip())
        await state.update_data(price_rub=rub)
        await message.answer("⭐ ВВЕДИТЕ ЦЕНУ В ЗВЁЗДАХ (0 = БЕСПЛАТНО):")
        await state.set_state(SetProductPrice.waiting_stars)
    except:
        await message.answer("❌ ВВЕДИТЕ ЧИСЛО!")

@dp.message(SetProductPrice.waiting_stars)
async def shop_set_price_stars(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    try:
        stars = int(message.text.strip())
        data = await state.get_data()
        product_id = data['product_id']
        price_rub = data['price_rub']
        
        conn = get_db()
        c = conn.cursor()
        c.execute("UPDATE products SET price_rub = ?, price_stars = ? WHERE id = ?", (price_rub, stars, product_id))
        conn.commit()
        conn.close()
        
        await message.answer(f"✅ ЦЕНЫ ДЛЯ ПАКА #{product_id} УСТАНОВЛЕНЫ!\n💰 {price_rub}₽\n⭐ {stars}⭐", reply_markup=get_admin_kb())
        await state.clear()
    except Exception as e:
        await message.answer(f"❌ ОШИБКА: {e}")
        await state.clear()

@dp.callback_query(F.data == "shop_requests")
async def shop_requests(callback: types.CallbackQuery):
    purchases = get_pending_product_purchases()
    if not purchases:
        await callback.answer("НЕТ ЗАПРОСОВ НА ПОКУПКУ!", show_alert=True)
        return
    
    for purchase_id, user_id, product_id, method, created_at in purchases:
        names = {1: "🍼 ДЕТСКОЕ", 2: "♥️ 0-8 ЛЕТ", 3: "🔞 10-18 ЛЕТ", 4: "🌟 ОБЩИЙ ПАК"}
        name = names.get(product_id, f"ПАК #{product_id}")
        
        text = f"🛒 ЗАПРОС #{purchase_id}\n👤 ПОЛЬЗОВАТЕЛЬ: {user_id}\n📦 ТОВАР: {name}\n💳 СПОСОБ: {method}\n📅 {created_at[:16]}"
        buttons = [
            [InlineKeyboardButton(text="✅ ВЫДАТЬ ТОВАР", callback_data=f"shop_approve_{purchase_id}_{user_id}_{product_id}")],
            [InlineKeyboardButton(text="❌ ОТКЛОНИТЬ", callback_data=f"shop_reject_{purchase_id}")]
        ]
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        await callback.message.answer(text, reply_markup=kb)
        await asyncio.sleep(0.3)

@dp.callback_query(F.data.startswith("shop_approve_"))
async def shop_approve(callback: types.CallbackQuery):
    parts = callback.data.split("_")
    purchase_id = int(parts[2])
    user_id = int(parts[3])
    product_id = int(parts[4])
    
    if not user_has_product_access(user_id, product_id):
        grant_product_access(user_id, product_id)
        videos = get_product_content(product_id)
        names = {1: "ДЕТСКОЕ", 2: "0-8 ЛЕТ", 3: "10-18 ЛЕТ", 4: "ОБЩИЙ"}
        name = names.get(product_id, f"ПАК #{product_id}")
        
        await callback.bot.send_message(user_id, f"✅✅✅ ОПЛАТА ПОДТВЕРЖДЕНА! ✅✅✅\n\n📦 ПАК \"{name}\" АКТИВИРОВАН!")
        
        if videos:
            await callback.bot.send_message(user_id, f"📹 ОТПРАВЛЯЮ {len(videos)} ВИДЕО...")
            for v in videos:
                if os.path.exists(v[0]):
                    try:
                        await callback.bot.send_video(user_id, FSInputFile(v[0]), caption=f"📦 {name}")
                        await asyncio.sleep(0.3)
                    except:
                        pass
            await callback.bot.send_message(user_id, f"✅ ВСЕ {len(videos)} ВИДЕО ОТПРАВЛЕНЫ!")
    
    approve_product_purchase(purchase_id, user_id, product_id)
    await callback.answer()
    await callback.message.edit_text(f"✅ ЗАПРОС #{purchase_id} ПОДТВЕРЖДЕН, ТОВАР ВЫДАН!")

@dp.callback_query(F.data.startswith("shop_reject_"))
async def shop_reject(callback: types.CallbackQuery):
    purchase_id = int(callback.data.split("_")[2])
    reject_product_purchase(purchase_id)
    await callback.answer()
    await callback.message.edit_text(f"❌ ЗАПРОС #{purchase_id} ОТКЛОНЕН")

@dp.callback_query(F.data == "shop_clear")
async def shop_clear_start(callback: types.CallbackQuery):
    buttons = [
        [InlineKeyboardButton(text="🍼 ПАК №1 - ДЕТСКОЕ", callback_data="clear_pack_1")],
        [InlineKeyboardButton(text="♥️ ПАК №2 - 0-8 ЛЕТ", callback_data="clear_pack_2")],
        [InlineKeyboardButton(text="🔞 ПАК №3 - 10-18 ЛЕТ", callback_data="clear_pack_3")],
        [InlineKeyboardButton(text="🌟 ПАК №4 - ОБЩИЙ", callback_data="clear_pack_4")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await callback.answer()
    await callback.message.answer("🗑️ ВЫБЕРИТЕ ПАК ДЛЯ ПОЛНОЙ ОЧИСТКИ (ВСЕ ВИДЕО БУДУТ УДАЛЕНЫ):", reply_markup=kb)

@dp.callback_query(F.data.startswith("clear_pack_"))
async def shop_clear_pack(callback: types.CallbackQuery):
    product_id = int(callback.data.split("_")[2])
    clear_product_content(product_id)
    names = {1: "ДЕТСКОЕ", 2: "0-8 ЛЕТ", 3: "10-18 ЛЕТ", 4: "ОБЩИЙ"}
    name = names.get(product_id, str(product_id))
    await callback.answer()
    await callback.message.edit_text(f"✅ ПАК \"{name}\" ОЧИЩЕН! ВСЕ ВИДЕО УДАЛЕНЫ.")

# ==================== АДМИН: РАССЫЛКА ====================

@dp.message(F.text == "📨 Рассылка", lambda m: is_admin(m.from_user.id))
async def broadcast_start(message: types.Message, state: FSMContext):
    await message.answer("📨 ВВЕДИТЕ ТЕКСТ ДЛЯ РАССЫЛКИ (МОЖНО С ФОТО):\n\n⚠️ РАССЫЛКА УЙДЕТ ВСЕМ ПОЛЬЗОВАТЕЛЯМ!", reply_markup=get_cancel_kb())
    await state.set_state(Broadcast.waiting)

@dp.message(Broadcast.waiting)
async def broadcast_preview(message: types.Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await admin_panel(message, state)
        return
    
    await state.update_data(broadcast_text=message.text or message.caption,
                           broadcast_photo=message.photo[-1].file_id if message.photo else None)
    
    buttons = [
        [InlineKeyboardButton(text="✅ ОТПРАВИТЬ РАССЫЛКУ", callback_data="confirm_broadcast")],
        [InlineKeyboardButton(text="❌ ОТМЕНА", callback_data="cancel_broadcast")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    
    if message.photo:
        await message.answer_photo(message.photo[-1].file_id, caption=f"📨 ПРЕВЬЮ РАССЫЛКИ:\n\n{message.caption}\n\nОТПРАВИТЬ?", reply_markup=kb)
    else:
        await message.answer(f"📨 ПРЕВЬЮ РАССЫЛКИ:\n\n{message.text}\n\nОТПРАВИТЬ?", reply_markup=kb)
    
    await state.set_state(Broadcast.confirm)

@dp.callback_query(F.data == "confirm_broadcast")
async def broadcast_confirm(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    text = data.get('broadcast_text')
    photo = data.get('broadcast_photo')
    
    conn = get_db()
    c = conn.cursor()
    users = c.execute("SELECT user_id FROM users").fetchall()
    conn.close()
    
    ok = 0
    for (uid,) in users:
        try:
            if photo:
                await callback.bot.send_photo(uid, photo, caption=text)
            else:
                await callback.bot.send_message(uid, text)
            ok += 1
            await asyncio.sleep(0.05)
        except:
            pass
    
    await callback.message.edit_text(f"✅ РАССЫЛКА ЗАВЕРШЕНА! ДОСТАВЛЕНО: {ok}")
    await callback.message.answer("👑 АДМИН ПАНЕЛЬ", reply_markup=get_admin_kb())
    await state.clear()

@dp.callback_query(F.data == "cancel_broadcast")
async def broadcast_cancel(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer("❌ РАССЫЛКА ОТМЕНЕНА")
    await callback.message.delete()
    await admin_panel(callback.message, state)
    await state.clear()

# ==================== АДМИН: БЭКАП ====================

@dp.message(F.text == "💾 Бэкап", lambda m: is_admin(m.from_user.id))
async def backup_menu_admin(message: types.Message):
    buttons = [
        [InlineKeyboardButton(text="💾 БЭКАП ТОЛЬКО БД", callback_data="backup_create")],
        [InlineKeyboardButton(text="📦 СКАЧАТЬ БД", callback_data="backup_db")]
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer("💾 БЭКАП СИСТЕМЫ", reply_markup=kb)

@dp.callback_query(F.data == "backup_create")
async def backup_create(callback: types.CallbackQuery):
    await callback.answer("⏳ СОЗДАНИЕ БЭКАПА...")
    
    name = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    path = f"{BACKUP_DIR}/{name}"
    
    try:
        shutil.copy2(SHARED_DB_PATH, path)
        await callback.message.answer_document(FSInputFile(path), caption=f"📦 {name}")
        os.remove(path)
    except Exception as e:
        await callback.answer(f"❌ ОШИБКА: {e}")

@dp.callback_query(F.data == "backup_db")
async def backup_db(callback: types.CallbackQuery):
    if os.path.exists(SHARED_DB_PATH):
        await callback.message.answer_document(FSInputFile(SHARED_DB_PATH), caption="📁 westvideo.db")
    else:
        await callback.answer("❌ БАЗА ДАННЫХ НЕ НАЙДЕНА!")

# ==================== ЗАПУСК БОТА ====================

async def set_commands():
    await bot.set_my_commands([BotCommand(command="start", description="🚀 ЗАПУСТИТЬ БОТА")])

async def clean_subscription_cache():
    while True:
        await asyncio.sleep(21600)
        subscription_cache.clear()
        logger.info("🧹 Кэш подписки очищен")

async def main():
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM notifications_queue WHERE is_sent = 0")
    conn.commit()
    conn.close()
    logger.info("🗑️ ОЧЕРЕДЬ УВЕДОМЛЕНИЙ ОЧИЩЕНА")
    
    await bot.delete_webhook(drop_pending_updates=True)
    logger.info("✅ WEBHOOK УДАЛЕН")
    
    username = await get_bot_username()
    logger.info(f"🤖 БОТ ЗАПУЩЕН КАК: @{username}")
    
    register_self_as_mirror()
    
    logger.info(f"👑 АДМИНЫ: {ADMIN_IDS}")
    logger.info(f"🪞 РЕЖИМ: {'ЗЕРКАЛО' if IS_MIRROR_MODE else 'ГЛАВНЫЙ'}")
    logger.info(f"💾 БАЗА ДАННЫХ: {SHARED_DB_PATH}")
    logger.info(f"📁 MEDIA ДИРЕКТОРИЯ: {MEDIA_DIR}")
    logger.info(f"📢 КАНАЛ ПРОВЕРКИ: @{get_sub_channel()}")
    
    asyncio.create_task(clean_subscription_cache())
    asyncio.create_task(watch_mirrors())
    
    await set_commands()
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("👋 БОТ ОСТАНОВЛЕН ВРУЧНУЮ")
    except Exception as e:
        logger.error(f"❌ КРИТИЧЕСКАЯ ОШИБКА: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)