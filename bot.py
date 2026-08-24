#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dreamSMS - Сервис активации через SMS
Telegram бот + Flask API сервер
"""

import os
import sqlite3
import secrets
import string
import time
import random
import threading
import requests
import hashlib
from pathlib import Path
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, render_template_string, send_from_directory, make_response, render_template, session, redirect, url_for
from flask_cors import CORS
from flask_session import Session
import telebot
from telebot import types
import telebot.apihelper as apihelper
from functools import wraps

# Конфигурация
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN_ID = 669994046
FLASK_PORT = 5026
DB_FILE = "dreamsms.db"

# Инициализация
TELEGRAM_API_BASE = os.environ.get('TELEGRAM_API_BASE', 'https://api.telegram.org')
apihelper.API_URL = f'{TELEGRAM_API_BASE}/bot{{0}}/{{1}}'
apihelper.FILE_URL = f'{TELEGRAM_API_BASE}/file/bot{{0}}/{{1}}'
apihelper.proxy = None
bot = telebot.TeleBot(BOT_TOKEN, threaded=True)
app = Flask(__name__)
CORS(app)

# Session configuration for admin panel
SESSION_DIR = Path(__file__).parent / 'admin_sessions'
SESSION_DIR.mkdir(exist_ok=True)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', secrets.token_hex(32))
app.config['SESSION_TYPE'] = 'filesystem'
app.config['SESSION_FILE_DIR'] = str(SESSION_DIR)
app.config['SESSION_PERMANENT'] = False
app.config['PERMANENT_SESSION_LIFETIME'] = 3600
Session(app)

# DreamID SSO Configuration for admin panel
DREAMID_CLIENT_ID = os.environ.get('DREAMID_CLIENT_ID', 'sms_admin')
DREAMID_CLIENT_SECRET = os.environ.get('DREAMID_CLIENT_SECRET', '')
DREAMID_AUTH_URL = os.environ.get('DREAMID_AUTH_URL', 'https://auth.dreampartners.online')
ALLOWED_USERNAME = 'dreamcatch_r'
ALLOWED_TELEGRAM_ID = 669994046

# База данных
def init_db():
    """Инициализация базы данных"""
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    
    # Таблица пользователей
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        phone_number TEXT UNIQUE,
        username TEXT,
        first_name TEXT,
        avatar_file_id TEXT,
        registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    # Миграция: добавляем avatar_file_id если его нет
    try:
        c.execute("PRAGMA table_info(users)")
        columns = [row[1] for row in c.fetchall()]
        if 'avatar_file_id' not in columns:
            c.execute('ALTER TABLE users ADD COLUMN avatar_file_id TEXT')
            conn.commit()
            print("SMS DB: Added avatar_file_id column")
    except Exception as e:
        print(f"SMS DB migration error: {e}")
    
    # Таблица сервисов
    c.execute('''CREATE TABLE IF NOT EXISTS services (
        service_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        service_name TEXT,
        api_key TEXT UNIQUE,
        is_active INTEGER DEFAULT 0,
        is_approved INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(user_id)
    )''')
    
    # Таблица кодов активации
    c.execute('''CREATE TABLE IF NOT EXISTS activations (
        activation_id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        phone_number TEXT,
        code TEXT,
        service_name TEXT,
        api_key TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        is_verified INTEGER DEFAULT 0,
        FOREIGN KEY (user_id) REFERENCES users(user_id)
    )''')
    
    # Таблица антиспама
    c.execute('''CREATE TABLE IF NOT EXISTS antispam (
        record_id INTEGER PRIMARY KEY AUTOINCREMENT,
        identifier TEXT,
        action_type TEXT,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    # Таблица для хранения токенов быстрого входа во время регистрации
    c.execute('''CREATE TABLE IF NOT EXISTS quick_login_pending (
        user_id INTEGER PRIMARY KEY,
        token TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    
    # Создание индексов для оптимизации производительности
    try:
        # Индекс для поиска по API ключу
        c.execute('''CREATE INDEX IF NOT EXISTS idx_services_api_key ON services(api_key)''')
        # Индекс для поиска активаций по коду
        c.execute('''CREATE INDEX IF NOT EXISTS idx_activations_code ON activations(code, is_verified)''')
        # Индекс для поиска активаций по пользователю
        c.execute('''CREATE INDEX IF NOT EXISTS idx_activations_user ON activations(user_id, is_verified, created_at)''')
        # Индекс для антиспама
        c.execute('''CREATE INDEX IF NOT EXISTS idx_antispam_identifier ON antispam(identifier, action_type, timestamp)''')
    except sqlite3.OperationalError:
        # Индексы уже существуют
        pass
    
    conn.commit()
    conn.close()

# Утилиты для работы с БД
def get_db():
    """Получение подключения к БД"""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn

def generate_api_key():
    """Генерация API ключа"""
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(32))

def generate_code():
    """Генерация 6-значного кода"""
    return ''.join([str(random.randint(0, 9)) for _ in range(6)])

def escape_html(text):
    """Экранирование HTML сущностей для Telegram"""
    if not text:
        return ""
    return str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

def get_avatar_file_id(user_id):
    """Получить file_id аватара пользователя из Telegram"""
    try:
        user_info = bot.get_chat(user_id)
        if hasattr(user_info, 'photo') and user_info.photo:
            return user_info.photo.big_file_id
        return None
    except Exception as e:
        print(f"Error getting avatar file_id for user {user_id}: {e}")
        return None

def normalize_phone(phone):
    """Нормализация номера телефона - только цифры"""
    if not phone:
        return ""
    # Убираем все символы кроме цифр
    return ''.join(filter(str.isdigit, str(phone)))

# Умная система защиты от злоупотреблений
def check_abuse(identifier, action_type, base_limit=100, period_seconds=60, adaptive=True):
    """Умная проверка на злоупотребления с адаптивными лимитами
    
    Args:
        identifier: Уникальный идентификатор (IP, user_id, api_key)
        action_type: Тип действия
        base_limit: Базовый лимит запросов (высокий для крупных сервисов)
        period_seconds: Период проверки в секундах
        adaptive: Использовать адаптивную защиту
    
    Returns:
        True если запрос разрешен, False если превышен лимит
    """
    conn = get_db()
    c = conn.cursor()
    
    # Очистка старых записей (храним только за последний час)
    c.execute("DELETE FROM antispam WHERE timestamp < datetime('now', '-1 hour')")
    
    # Проверка количества действий за период
    cutoff_time = datetime.now() - timedelta(seconds=period_seconds)
    c.execute("""
        SELECT COUNT(*) as count FROM antispam 
        WHERE identifier = ? AND action_type = ? AND timestamp > ?
    """, (identifier, action_type, cutoff_time))
    
    count = c.fetchone()['count']
    
    # Адаптивная защита: увеличиваем лимит для API запросов
    # Для валидных API ключей устанавливаем очень высокие лимиты
    if adaptive and action_type == "api_send":
        # Для API запросов увеличиваем лимит в 10 раз для крупных сервисов
        # Это позволяет обрабатывать до 2000 запросов в минуту с одного IP+ключ
        limit = base_limit * 10
    else:
        limit = base_limit
    
    # Проверка на подозрительную активность (слишком много запросов за короткое время)
    if count >= limit:
        # Логирование подозрительной активности
        print(f"⚠️ Suspicious activity detected: {identifier} - {count} requests in {period_seconds}s")
        conn.close()
        return False
    
    # Добавление записи
    c.execute("INSERT INTO antispam (identifier, action_type) VALUES (?, ?)", 
              (identifier, action_type))
    conn.commit()
    conn.close()
    
    return True

# Обратная совместимость
def check_spam(identifier, action_type, limit=5, period_seconds=60):
    """Обратная совместимость со старой функцией"""
    return check_abuse(identifier, action_type, limit, period_seconds, adaptive=False)

# Функции для админ-панели
def verify_telegram_webapp_data(init_data: str):
    """Проверка и парсинг данных Telegram WebApp"""
    try:
        if not init_data or not BOT_TOKEN:
            return None
        
        import urllib.parse
        import json
        parsed_data = dict(urllib.parse.parse_qsl(init_data))
        
        if 'hash' not in parsed_data:
            return None
        received_hash = parsed_data.pop('hash')
        
        import hmac
        secret_key = hmac.new(
            key=b"WebAppData",
            msg=BOT_TOKEN.encode(),
            digestmod=hashlib.sha256
        ).digest()
        
        data_check_string = '\n'.join(f"{k}={v}" for k, v in sorted(parsed_data.items()))
        
        calculated_hash = hmac.new(
            key=secret_key,
            msg=data_check_string.encode('utf-8'),
            digestmod=hashlib.sha256
        ).hexdigest()
        
        if calculated_hash != received_hash:
            return None
        
        user_data = {}
        if 'user' in parsed_data:
            user_json = parsed_data['user']
            user_data = json.loads(user_json)
        
        return user_data
    except Exception as e:
        print(f"Ошибка проверки Telegram данных: {e}")
        return None

def admin_required(f):
    """Декоратор для проверки авторизации админа"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # Проверяем авторизацию через Telegram WebApp
        init_data = request.headers.get('X-Telegram-Init-Data') or request.args.get('tgWebAppData')
        if init_data:
            user_data = verify_telegram_webapp_data(init_data)
            if user_data and user_data.get('id') == ALLOWED_TELEGRAM_ID:
                session['authenticated'] = True
                session['username'] = user_data.get('username', 'admin')
                session['telegram_id'] = user_data.get('id')
                return f(*args, **kwargs)
        
        # Обычная проверка сессии
        if 'authenticated' not in session or not session['authenticated']:
            if request.path.startswith('/api/admin/'):
                return jsonify({'error': 'Требуется авторизация'}), 401
            return redirect(url_for('admin_login'))
        
        # Дополнительная проверка Telegram ID
        if session.get('telegram_id') != ALLOWED_TELEGRAM_ID:
            session.clear()
            return redirect(url_for('admin_login'))
        
        return f(*args, **kwargs)
    return decorated_function

# Декоратор для проверки регистрации
def registered_only(handler):
    """Декоратор для проверки регистрации пользователя"""
    @wraps(handler)
    def wrapper(message):
        user_id = message.from_user.id
        conn = get_db()
        c = conn.cursor()
        c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
        user = c.fetchone()
        conn.close()
        
        if not user:
            bot.send_message(
                message.chat.id,
                "❌ Вы не зарегистрированы!\n\n"
                "Используйте /start для регистрации.",
                parse_mode='Markdown'
            )
            return
        
        return handler(message)
    return wrapper

# Обработчики бота
@bot.message_handler(commands=['start'])
def start(message):
    """Команда /start"""
    user_id = message.from_user.id
    command_text = message.text or ''

    # Проверка на QR вход (qr_<token>)
    if '/start qr_' in command_text:
        token = command_text.split('qr_', 1)[1].strip()
        if token:
            handle_qr_login(message, token)
            return

    # Проверка на быстрый вход
    if command_text.startswith('/start quick_login_'):
        token = command_text.replace('/start quick_login_', '').strip()
        if token:
            handle_quick_login(message, token)
            return

    # Проверка, зарегистрирован ли пользователь
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    user = c.fetchone()
    conn.close()
    
    if user:
        # Пользователь уже зарегистрирован
        show_main_menu(message.chat.id)
    else:
        # Новый пользователь - запрос контакта
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        button = types.KeyboardButton("📱 Отправить номер телефона", request_contact=True)
        markup.add(button)
        
        bot.send_message(
            message.chat.id,
            "🌟 <b>Добро пожаловать в dreamSMS!</b>\n\n"
            "🔐 <b>Что это такое?</b>\n"
            "Это сервис для получения кодов активации через Telegram!\n\n"
            "📱 <b>Как это работает?</b>\n"
            "• Вы регистрируетесь здесь с номером телефона\n"
            "• Когда сайт использует наш сервис для отправки кода\n"
            "• Код придет сюда в Telegram, а не в SMS!\n"
            "• Вы просто копируете код и вставляете на сайте\n\n"
            "✨ <b>Преимущества:</b>\n"
            "• Коды приходят мгновенно\n"
            "• Не нужно ждать SMS\n"
            "• Все коды в одном месте\n"
            "• Работает даже без интернета на телефоне\n\n"
            "📱 <b>Для регистрации отправьте свой номер телефона:</b>",
            parse_mode='HTML',
            reply_markup=markup
        )

def handle_quick_login(message, token):
    """Обработка быстрого входа через Telegram"""
    user_id = message.from_user.id
    
    # Проверка, зарегистрирован ли пользователь
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    user = c.fetchone()
    
    if not user:
        # Пользователь не зарегистрирован - сохраняем токен и запрашиваем номер телефона
        # Сохраняем токен в БД для последующего использования
        try:
            c.execute("""
                INSERT OR REPLACE INTO quick_login_pending (user_id, token, created_at)
                VALUES (?, ?, datetime('now'))
            """, (user_id, token))
            conn.commit()
        except sqlite3.OperationalError:
            # Таблица может не существовать, создадим ее
            try:
                c.execute("""
                    CREATE TABLE IF NOT EXISTS quick_login_pending (
                        user_id INTEGER PRIMARY KEY,
                        token TEXT NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                c.execute("""
                    INSERT INTO quick_login_pending (user_id, token)
                    VALUES (?, ?)
                """, (user_id, token))
                conn.commit()
            except Exception as e:
                print(f"Error creating quick_login_pending table: {e}")
        
        conn.close()
        
        # Запрашиваем номер телефона для регистрации
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        button = types.KeyboardButton("📱 Отправить номер телефона", request_contact=True)
        markup.add(button)
        
        bot.send_message(
            message.chat.id,
            "🌟 <b>Быстрая регистрация для входа в dreamID!</b>\n\n"
            "Для входа нужно зарегистрироваться в dreamSMS.\n"
            "📱 <b>Отправьте свой номер телефона:</b>",
            parse_mode='HTML',
            reply_markup=markup
        )
        return
    
    conn.close()
    
    # Формируем ссылку напрямую - проверка токена будет на стороне auth
    # Используем переменную окружения или дефолтный URL
    auth_base_url = os.environ.get('AUTH_BASE_URL', 'https://auth.dreampartners.online')
    
    # Проверяем токен через API auth для получения параметров SSO
    import requests
    auth_api_url = f"{auth_base_url}/api/quick-login/verify"
    
    try:
        # Получаем telegram_username напрямую из объекта сообщения
        telegram_username = message.from_user.username or None
        avatar_url = user['avatar_url'] if user['avatar_url'] else None
        first_name = user['first_name'] if user['first_name'] else message.from_user.first_name or None
        
        print(f"[Quick Login] Checking token: {token[:10]}... for user_id: {user_id}, phone: {user['phone_number']}, username: {telegram_username}")
        response = requests.post(
            auth_api_url,
            json={
                "token": token,
                "user_id": user_id,
                "phone": user['phone_number'],
                "telegram_username": telegram_username,  # Передаем напрямую из Telegram
                "avatar_url": avatar_url,  # Передаем аватар
                "first_name": first_name  # Передаем имя
            },
            timeout=10
        )
        
        print(f"[Quick Login] Response status: {response.status_code}")
        print(f"[Quick Login] Response text: {response.text[:200]}")
        
        if response.status_code == 200:
            data = response.json()
            if data.get('success'):
                auth_url = data.get('auth_url')
                
                print(f"[Quick Login] Success! Auth URL: {auth_url[:100]}...")
                
                # Отправляем inline кнопку с ссылкой
                markup = types.InlineKeyboardMarkup()
                markup.add(types.InlineKeyboardButton(
                    "🚀 Войти в dreamID",
                    url=auth_url
                ))
                
                bot.send_message(
                    message.chat.id,
                    "✅ <b>Быстрый вход готов!</b>\n\n"
                    "Нажмите на кнопку ниже, чтобы войти в систему:\n\n"
                    "🔐 <b>Ваш аккаунт:</b>\n"
                    f"📱 Телефон: <code>{escape_html(user['phone_number'])}</code>\n"
                    f"👤 Имя: {escape_html(user['first_name'])}",
                    parse_mode='HTML',
                    reply_markup=markup
                )
            else:
                error = data.get('error', 'Неизвестная ошибка')
                print(f"[Quick Login] API Error: {error}")
                # Улучшенное сообщение об ошибке
                error_msg = "Токен истек или некорректный. Попробуйте войти еще раз с сайта."
                if "expired" in error.lower() or "истек" in error.lower():
                    error_msg = "Токен истек. Попробуйте войти еще раз с сайта."
                elif "invalid" in error.lower() or "некоррект" in error.lower():
                    error_msg = "Токен некорректный. Попробуйте войти еще раз с сайта."
                
                bot.send_message(
                    message.chat.id,
                    f"❌ <b>{error_msg}</b>",
                    parse_mode='HTML'
                )
        else:
            error_text = response.text[:200] if response.text else ""
            print(f"[Quick Login] HTTP Error {response.status_code}: {error_text}")
            
            # Улучшенное сообщение об ошибке
            error_msg = "Токен истек или некорректный. Попробуйте войти еще раз с сайта."
            try:
                if response.text:
                    error_data = response.json()
                    error_text_in = error_data.get('error', '')
                    if "expired" in error_text_in.lower() or "истек" in error_text_in.lower():
                        error_msg = "Токен истек. Попробуйте войти еще раз с сайта."
                    elif "invalid" in error_text_in.lower() or "некоррект" in error_text_in.lower():
                        error_msg = "Токен некорректный. Попробуйте войти еще раз с сайта."
            except:
                pass
            
            bot.send_message(
                message.chat.id,
                f"❌ <b>{error_msg}</b>",
                parse_mode='HTML'
            )
    except requests.exceptions.Timeout:
        print(f"[Quick Login] Timeout error")
        bot.send_message(
            message.chat.id,
            "❌ <b>Таймаут соединения</b>\n\n"
            "Сервер авторизации не отвечает. Попробуйте позже.",
            parse_mode='HTML'
        )
    except requests.exceptions.ConnectionError as e:
        print(f"[Quick Login] Connection error: {e}")
        bot.send_message(
            message.chat.id,
            f"❌ <b>Ошибка соединения</b>\n\n"
            f"<b>Детали:</b> <code>{escape_html(str(e))}</code>\n\n"
            f"Не удалось подключиться к серверу авторизации.\n"
            f"Проверьте доступность: {auth_base_url}",
            parse_mode='HTML'
        )
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        print(f"[Quick Login] Unexpected error: {e}")
        print(f"[Quick Login] Traceback: {error_trace}")
        bot.send_message(
            message.chat.id,
            f"❌ <b>Неожиданная ошибка</b>\n\n"
            f"<b>Тип:</b> {type(e).__name__}\n"
            f"<b>Сообщение:</b> <code>{escape_html(str(e))}</code>\n\n"
            f"Попробуйте позже или используйте обычный вход.",
            parse_mode='HTML'
        )

def handle_qr_login(message, token):
    """Обработка входа по QR-коду"""
    user_id = message.from_user.id

    # Проверяем, зарегистрирован ли пользователь
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    user = c.fetchone()
    conn.close()

    if not user:
        # Не зарегистрирован - предлагаем регистрацию
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        button = types.KeyboardButton("📱 Отправить номер телефона", request_contact=True)
        markup.add(button)

        # Сохраняем токен для последующего использования
        conn = get_db()
        c = conn.cursor()
        try:
            c.execute("""
                INSERT OR REPLACE INTO quick_login_pending (user_id, token, created_at)
                VALUES (?, ?, datetime('now'))
            """, (user_id, token))
            conn.commit()
        except sqlite3.OperationalError:
            c.execute("""
                CREATE TABLE IF NOT EXISTS quick_login_pending (
                    user_id INTEGER PRIMARY KEY,
                    token TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            c.execute("INSERT INTO quick_login_pending (user_id, token) VALUES (?, ?)", (user_id, token))
            conn.commit()
        conn.close()

        bot.send_message(
            message.chat.id,
            "🌟 <b>Для входа по QR-коду нужна регистрация</b>\n\n"
            "📱 <b>Отправьте свой номер телефона:</b>",
            parse_mode='HTML',
            reply_markup=markup
        )
        return

    # Пользователь зарегистрирован - выполняем вход
    auth_base_url = os.environ.get('AUTH_BASE_URL', 'https://auth.dreampartners.online')
    auth_api_url = f"{auth_base_url}/api/quick-login/verify"

    try:
        telegram_username = message.from_user.username or None
        first_name = user['first_name'] if user['first_name'] else message.from_user.first_name or None

        response = requests.post(
            auth_api_url,
            json={
                "token": token,
                "user_id": user_id,
                "phone": user['phone_number'],
                "telegram_username": telegram_username,
                "first_name": first_name
            },
            timeout=10
        )

        if response.status_code == 200:
            data = response.json()
            if data.get('success'):
                # Успешный вход - показываем галочку
                bot.send_message(
                    message.chat.id,
                    "✅ <b>Вход выполнен успешно!</b>\n\n"
                    "Вы вошли в dreamID. Можете вернуться на сайт.",
                    parse_mode='HTML'
                )
            else:
                error = data.get('error', 'Неизвестная ошибка')
                bot.send_message(
                    message.chat.id,
                    f"❌ <b>Ошибка:</b> {escape_html(error)}",
                    parse_mode='HTML'
                )
        else:
            bot.send_message(
                message.chat.id,
                "❌ Ошибка сервера. Попробуйте позже.",
                parse_mode='HTML'
            )
    except Exception as e:
        print(f"[QR Login] Error: {e}")
        bot.send_message(
            message.chat.id,
            "❌ Ошибка при входе. Попробуйте еще раз.",
            parse_mode='HTML'
        )

@bot.message_handler(content_types=['contact'])
def handle_contact(message):
    """Обработка контакта при регистрации"""
    if message.contact is not None:
        user_id = message.from_user.id
        
        # Проверка, что это свой контакт
        if message.contact.user_id != user_id:
            bot.send_message(
                message.chat.id,
                "❌ Отправьте свой собственный контакт!",
                reply_markup=types.ReplyKeyboardRemove()
            )
            return
        
        phone = message.contact.phone_number
        username = message.from_user.username or ""
        first_name = message.from_user.first_name or ""
        
        # Сохраняем file_id аватара
        avatar_file_id = None
        try:
            if message.from_user.photo:
                avatar_file_id = message.from_user.photo.big_file_id
        except Exception as e:
            print(f"Error getting avatar file_id: {e}")
        
        # Сохранение в БД
        conn = get_db()
        c = conn.cursor()
        
        try:
            c.execute("""
                INSERT INTO users (user_id, phone_number, username, first_name, avatar_file_id) 
                VALUES (?, ?, ?, ?, ?)
            """, (user_id, phone, username, first_name, avatar_file_id))
            conn.commit()
            
            # Проверяем, есть ли сохраненный токен для быстрого входа
            c.execute("SELECT token FROM quick_login_pending WHERE user_id = ?", (user_id,))
            pending_token = c.fetchone()
            
            if pending_token:
                # Удаляем токен из pending
                token = pending_token['token']
                c.execute("DELETE FROM quick_login_pending WHERE user_id = ?", (user_id,))
                conn.commit()
                conn.close()
                
                # Завершаем быстрый вход
                complete_quick_login_after_registration(message, token, phone)
                return
            
            conn.close()
            
            bot.send_message(
                message.chat.id,
                "🎉 <b>Регистрация успешна!</b>\n\n"
                f"📱 Номер: <code>{escape_html(phone)}</code>\n"
                f"👤 Имя: {escape_html(first_name)}\n\n"
                "✅ <b>Теперь вы готовы получать коды!</b>\n\n"
                "🔐 <b>Что дальше?</b>\n"
                "• Когда сайт использует наш сервис для отправки кода\n"
                "• Код придет сюда в Telegram\n"
                "• Просто скопируйте его и вставьте на сайте\n\n"
                "💡 <b>Совет:</b> Добавьте этот бот в избранное, чтобы не потерять коды!\n\n"
                "🚀 <b>Готово! Теперь коды от наших партнеров будут приходить сюда.</b>",
                parse_mode='HTML',
                reply_markup=types.ReplyKeyboardRemove()
            )
            
            show_main_menu(message.chat.id)
            
        except sqlite3.IntegrityError:
            conn.close()
            bot.send_message(
                message.chat.id,
                "❌ Этот номер уже зарегистрирован!",
                reply_markup=types.ReplyKeyboardRemove()
            )

def complete_quick_login_after_registration(message, token, phone):
    """Завершение быстрого входа после регистрации в SMS боте"""
    user_id = message.from_user.id
    auth_base_url = os.environ.get('AUTH_BASE_URL', 'https://auth.dreampartners.online')
    auth_api_url = f"{auth_base_url}/api/quick-login/verify"
    
    # Получаем данные из Telegram напрямую
    telegram_username = message.from_user.username or None
    first_name = message.from_user.first_name or None
    
    # Сохраняем file_id аватара
    avatar_file_id = None
    try:
        if message.from_user.photo:
            avatar_file_id = message.from_user.photo.big_file_id
    except Exception as e:
        print(f"Error getting avatar file_id: {e}")
    
    import requests
    try:
        print(f"[Quick Login After Reg] Completing quick login for user_id: {user_id}, phone: {phone}, username: {telegram_username}")
        response = requests.post(
            auth_api_url,
            json={
                "token": token,
                "user_id": user_id,
                "phone": phone,
                "telegram_username": telegram_username,
                "avatar_file_id": avatar_file_id,  # Передаем file_id аватара
                "first_name": first_name
            },
            timeout=10
        )
        
        if response.status_code == 200:
            data = response.json()
            if data.get('success'):
                auth_url = data.get('auth_url')
                
                markup = types.InlineKeyboardMarkup()
                markup.add(types.InlineKeyboardButton(
                    "🚀 Войти в dreamID",
                    url=auth_url
                ))
                
                bot.send_message(
                    message.chat.id,
                    "✅ <b>Регистрация и вход завершены!</b>\n\n"
                    "🎉 <b>Добро пожаловать в dreamID!</b>\n\n"
                    "Нажмите на кнопку ниже, чтобы войти в систему:",
                    parse_mode='HTML',
                    reply_markup=markup
                )
            else:
                error = data.get('error', 'Неизвестная ошибка')
                # Улучшенное сообщение об ошибке
                error_msg = "Токен истек или некорректный. Попробуйте войти еще раз с сайта."
                if "expired" in error.lower() or "истек" in error.lower():
                    error_msg = "Токен истек. Попробуйте войти еще раз с сайта."
                elif "invalid" in error.lower() or "некоррект" in error.lower():
                    error_msg = "Токен некорректный. Попробуйте войти еще раз с сайта."
                
                bot.send_message(
                    message.chat.id,
                    f"❌ <b>{error_msg}</b>\n\n"
                    "Регистрация в dreamSMS прошла успешно!\n"
                    "Вы можете использовать обычный вход через SMS коды.",
                    parse_mode='HTML'
                )
        else:
            error_text = response.text[:200] if response.text else ""
            error_msg = "Токен истек или некорректный. Попробуйте войти еще раз с сайта."
            
            bot.send_message(
                message.chat.id,
                f"❌ <b>{error_msg}</b>\n\n"
                "Регистрация в dreamSMS прошла успешно!\n"
                "Вы можете использовать обычный вход через SMS коды.",
                parse_mode='HTML'
            )
    except Exception as e:
        print(f"[Quick Login After Reg] Error: {e}")
        bot.send_message(
            message.chat.id,
            "⚠️ <b>Регистрация прошла успешно!</b>\n\n"
            "Однако не удалось завершить быстрый вход.\n"
            "Вы можете использовать обычный вход через SMS коды на сайте.",
            parse_mode='HTML'
        )

@bot.message_handler(content_types=['photo'])
def handle_photo(message):
    """Обработка фото с QR-кодом для входа"""
    user_id = message.from_user.id

    # Удаляем фото с QR-кодом из чата
    try:
        bot.delete_message(message.chat.id, message.message_id)
    except Exception as e:
        print(f"[QR] Could not delete photo: {e}")

    # Проверяем, зарегистрирован ли пользователь
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    user = c.fetchone()
    conn.close()

    if not user:
        bot.send_message(
            message.chat.id,
            "❌ Вы не зарегистрированы. Отправьте /start для регистрации.",
            parse_mode='HTML'
        )
        return

    # Пытаемся скачать и распознать QR-код
    try:
        # Получаем file_id самого большого фото
        file_id = message.photo[-1].file_id
        file_info = bot.get_file(file_id)
        downloaded_file = bot.download_file(file_info.file_path)

        # Сохраняем во временный файл
        import tempfile
        import os
        with tempfile.NamedTemporaryFile(suffix='.jpg', delete=False) as tmp:
            tmp.write(downloaded_file)
            tmp_path = tmp.name

        # Пытаемся распознать QR-код
        qr_data = decode_qr_from_file(tmp_path)

        # Удаляем временный файл
        os.unlink(tmp_path)

        if not qr_data:
            bot.send_message(
                message.chat.id,
                "❌ Не удалось распознать QR-код. Убедитесь, что фото четкое.",
                parse_mode='HTML'
            )
            return

        print(f"[QR Login] Decoded QR data: {qr_data}")

        # Извлекаем токен из QR-кода
        token = None

        # 1) Прямой формат: qr_<token>
        if qr_data.startswith('qr_'):
            token = qr_data[3:]
        # 2) Ссылка на бота: https://t.me/dream_smsbot?start=qr_<token>
        elif 'qr_' in qr_data and 'dream_smsbot' in qr_data:
            token = qr_data.split('qr_', 1)[1].strip()
        # 3) Это URL (короткая ссылка) - нужно перейти по редиректу
        elif qr_data.startswith('http://') or qr_data.startswith('https://'):
            try:
                print(f"[QR Login] Following redirect for: {qr_data}")
                # Не следуем редиректам чтобы получить Location header
                resp = requests.head(qr_data, allow_redirects=False, timeout=5)
                if resp.status_code in (301, 302, 303, 307, 308):
                    final_url = resp.headers.get('Location', '')
                    print(f"[QR Login] Redirected to: {final_url}")
                else:
                    # Попробуем GET с allow_redirects
                    resp = requests.get(qr_data, allow_redirects=True, timeout=5)
                    final_url = resp.url
                    print(f"[QR Login] Final URL: {final_url}")

                # Теперь парсим токен из финальной ссылки
                if 'qr_' in final_url and 'dream_smsbot' in final_url:
                    token = final_url.split('qr_', 1)[1].strip()
                elif 'start=qr_' in final_url:
                    token = final_url.split('start=qr_', 1)[1].strip()
            except Exception as e:
                print(f"[QR Login] Error following redirect: {e}")

        if not token:
            bot.send_message(
                message.chat.id,
                "❌ Это не QR-код для входа в dreamID.",
                parse_mode='HTML'
            )
            return

        if not token:
            bot.send_message(
                message.chat.id,
                "❌ Не удалось извлечь токен из QR-кода.",
                parse_mode='HTML'
            )
            return

        # Показываем "Обработка..."
        processing_msg = bot.send_message(
            message.chat.id,
            "⏳ <b>Обработка...</b>",
            parse_mode='HTML'
        )

        # Вызываем API auth для верификации
        auth_base_url = os.environ.get('AUTH_BASE_URL', 'https://auth.dreampartners.online')
        auth_api_url = f"{auth_base_url}/api/quick-login/verify"

        telegram_username = message.from_user.username or None
        first_name = user['first_name'] if user['first_name'] else message.from_user.first_name or None

        response = requests.post(
            auth_api_url,
            json={
                "token": token,
                "user_id": user_id,
                "phone": user['phone_number'],
                "telegram_username": telegram_username,
                "first_name": first_name
            },
            timeout=10
        )

        if response.status_code == 200:
            data = response.json()
            if data.get('success'):
                # Заменяем "Обработка..." на "Успешный вход!"
                try:
                    bot.edit_message_text(
                        "✅ <b>Вход выполнен успешно!</b>\n\n"
                        "Вы вошли в dreamID. Можете вернуться на сайт.",
                        message.chat.id,
                        processing_msg.message_id,
                        parse_mode='HTML'
                    )
                except:
                    bot.send_message(
                        message.chat.id,
                        "✅ <b>Вход выполнен успешно!</b>\n\n"
                        "Вы вошли в dreamID. Можете вернуться на сайт.",
                        parse_mode='HTML'
                    )
            else:
                error = data.get('error', 'Неизвестная ошибка')
                try:
                    bot.edit_message_text(
                        f"❌ <b>Ошибка:</b> {escape_html(error)}",
                        message.chat.id,
                        processing_msg.message_id,
                        parse_mode='HTML'
                    )
                except:
                    bot.send_message(
                        message.chat.id,
                        f"❌ <b>Ошибка:</b> {escape_html(error)}",
                        parse_mode='HTML'
                    )
        else:
            try:
                bot.edit_message_text(
                    "❌ Ошибка сервера. Попробуйте позже.",
                    message.chat.id,
                    processing_msg.message_id,
                    parse_mode='HTML'
                )
            except:
                bot.send_message(
                    message.chat.id,
                    "❌ Ошибка сервера. Попробуйте позже.",
                    parse_mode='HTML'
                )

    except Exception as e:
        print(f"[QR Login] Error: {e}")
        import traceback
        traceback.print_exc()
        bot.send_message(
            message.chat.id,
            "❌ Ошибка при обработке QR-кода. Попробуйте еще раз.",
            parse_mode='HTML'
        )

def decode_qr_from_file(file_path):
    """Декодирование QR-кода из файла"""
    try:
        # Пробуем использовать pyzbar
        from pyzbar.pyzbar import decode
        from PIL import Image
        
        img = Image.open(file_path)
        decoded_objects = decode(img)
        
        for obj in decoded_objects:
            return obj.data.decode('utf-8')
        
        return None
    except ImportError:
        print("[QR] pyzbar not installed, trying alternative method")
        # Альтернативный метод черезopencv
        try:
            import cv2
            img = cv2.imread(file_path)
            detector = cv2.QRCodeDetector()
            data, _, _ = detector.detectAndDecode(img)
            return data if data else None
        except ImportError:
            print("[QR] opencv not available")
            return None
    except Exception as e:
        print(f"[QR] Decode error: {e}")
        return None

def show_main_menu(chat_id):
    """Показ главного меню"""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id = ?", (chat_id,))
    user = c.fetchone()
    
    # Подсчет активных кодов
    c.execute("""
        SELECT COUNT(*) as count FROM activations 
        WHERE user_id = ? AND is_verified = 0 
        AND datetime(created_at) > datetime('now', '-10 minutes')
    """, (chat_id,))
    active_codes_count = c.fetchone()['count']
    conn.close()
    
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(
        types.InlineKeyboardButton(f"📋 Мои коды ({active_codes_count})", callback_data="active_codes"),
        types.InlineKeyboardButton("👤 Мой профиль", callback_data="my_profile"),
        types.InlineKeyboardButton("❓ Помощь и инструкции", callback_data="help_info")
    )
    
    welcome_text = (
        "🏠 <b>Главное меню dreamSMS</b>\n\n"
        "👋 <b>Привет, {name}!</b>\n\n"
        "🔐 <b>Ваш номер зарегистрирован</b>\n"
        "📱 <code>{phone}</code>\n\n"
        "✨ <b>Что дальше?</b>\n"
        "• Заходите на сайты наших партнеров\n"
        "• Вводите свой номер телефона\n"
        "• Код придет сюда вместо SMS!\n\n"
        "📋 <b>Активных кодов:</b> {codes_count}\n\n"
        "Выберите действие:"
    ).format(
        name=escape_html(user['first_name']) if user else "Пользователь",
        phone=escape_html(user['phone_number']) if user else "Неизвестно",
        codes_count=active_codes_count
    )
    
    bot.send_message(
        chat_id,
        welcome_text,
        parse_mode='HTML',
        reply_markup=markup
    )

@bot.callback_query_handler(func=lambda call: call.data == "main_menu")
def callback_main_menu(call):
    """Возврат в главное меню"""
    bot.delete_message(call.message.chat.id, call.message.message_id)
    show_main_menu(call.message.chat.id)

@bot.callback_query_handler(func=lambda call: call.data == "my_profile")
def callback_my_profile(call):
    """Раздел Мой профиль"""
    user_id = call.from_user.id
    
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    user = c.fetchone()
    
    # Подсчет статистики
    c.execute("""
        SELECT COUNT(*) as count FROM activations 
        WHERE user_id = ? AND is_verified = 1
    """, (user_id,))
    verified_codes = c.fetchone()['count']
    
    c.execute("""
        SELECT COUNT(*) as count FROM activations 
        WHERE user_id = ? AND is_verified = 0 
        AND datetime(created_at) > datetime('now', '-10 minutes')
    """, (user_id,))
    active_codes = c.fetchone()['count']
    
    c.execute("SELECT * FROM services WHERE user_id = ?", (user_id,))
    service = c.fetchone()
    conn.close()
    
    text = (
        "👤 <b>Мой профиль</b>\n\n"
        "📱 <b>Номер телефона:</b>\n"
        "<code>{phone}</code>\n\n"
        "👤 <b>Имя:</b> {name}\n"
        "🆔 <b>ID:</b> <code>{user_id}</code>\n\n"
        "📊 <b>Статистика:</b>\n"
        "• Проверенных кодов: {verified}\n"
        "• Активных кодов: {active}\n\n"
    ).format(
        phone=escape_html(user['phone_number']),
        name=escape_html(user['first_name']),
        user_id=user_id,
        verified=verified_codes,
        active=active_codes
    )
    
    markup = types.InlineKeyboardMarkup(row_width=1)
    
    if service:
        service_status = "✅ Активен" if service['is_active'] else "❌ Неактивен"
        service_approved = "✅ Одобрен" if service['is_approved'] else "⏳ На модерации"
        
        text += (
            "🔑 <b>Мой сервис:</b>\n"
            "• Название: <code>{service_name}</code>\n"
            "• Статус: {status}\n"
            "• Модерация: {approved}\n\n"
        ).format(
            service_name=escape_html(service['service_name']),
            status=service_status,
            approved=service_approved
        )
        
        markup.add(types.InlineKeyboardButton("🔑 Управление сервисом", callback_data="my_service"))
    else:
        text += "🔑 <b>У вас нет сервиса</b>\n"
        markup.add(types.InlineKeyboardButton("➕ Создать сервис", callback_data="create_service"))
    
    markup.add(
        types.InlineKeyboardButton("📋 Мои коды", callback_data="active_codes"),
        types.InlineKeyboardButton("🔙 Главное меню", callback_data="main_menu")
    )
    
    bot.edit_message_text(
        text,
        call.message.chat.id,
        call.message.message_id,
        parse_mode='HTML',
        reply_markup=markup
    )

@bot.callback_query_handler(func=lambda call: call.data == "my_service")
def callback_my_service(call):
    """Управление сервисом"""
    user_id = call.from_user.id
    
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM services WHERE user_id = ?", (user_id,))
    service = c.fetchone()
    conn.close()
    
    if not service:
        # Сервис не создан
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(
            types.InlineKeyboardButton("➕ Создать сервис", callback_data="create_service"),
            types.InlineKeyboardButton("🔙 Назад", callback_data="my_profile")
        )
        
        bot.edit_message_text(
            "🔑 <b>Мой сервис</b>\n\n"
            "У вас еще нет сервиса.\n"
            "Создайте его, чтобы получить доступ к API!",
            call.message.chat.id,
            call.message.message_id,
            parse_mode='HTML',
            reply_markup=markup
        )
    else:
        # Сервис существует
        status = "✅ Активен" if service['is_active'] else "❌ Неактивен"
        approved = "✅ Одобрен" if service['is_approved'] else "⏳ На модерации"
        
        text = (
            f"🔑 <b>Мой сервис</b>\n\n"
            f"📝 Название: <code>{escape_html(service['service_name'])}</code>\n"
            f"🔐 API ключ: <code>{escape_html(service['api_key']) if service['is_approved'] else 'Ожидает одобрения'}</code>\n"
            f"📊 Статус: {status}\n"
            f"🎯 Модерация: {approved}\n"
        )
        
        markup = types.InlineKeyboardMarkup(row_width=2)
        
        if service['is_approved']:
            if service['is_active']:
                markup.add(types.InlineKeyboardButton("⏸ Отключить", callback_data="toggle_service"))
            else:
                markup.add(types.InlineKeyboardButton("▶️ Включить", callback_data="toggle_service"))
            
            markup.add(
                types.InlineKeyboardButton("🔄 Обновить API ключ", callback_data="regenerate_key"),
                types.InlineKeyboardButton("🗑 Удалить сервис", callback_data="delete_service")
            )
        
        markup.add(types.InlineKeyboardButton("🔙 Назад", callback_data="my_profile"))
        
        bot.edit_message_text(
            text,
            call.message.chat.id,
            call.message.message_id,
            parse_mode='HTML',
            reply_markup=markup
        )

@bot.callback_query_handler(func=lambda call: call.data == "create_service")
def callback_create_service(call):
    """Создание сервиса - запрос названия"""
    bot.edit_message_text(
        "📝 <b>Создание сервиса</b>\n\n"
        "Введите название вашего сервиса:",
        call.message.chat.id,
        call.message.message_id,
        parse_mode='HTML'
    )
    
    bot.register_next_step_handler(call.message, process_service_name)

def process_service_name(message):
    """Обработка названия сервиса"""
    user_id = message.from_user.id
    service_name = message.text.strip()
    
    if len(service_name) < 3 or len(service_name) > 50:
        bot.send_message(
            message.chat.id,
            "❌ Название должно быть от 3 до 50 символов!"
        )
        show_main_menu(message.chat.id)
        return
    
    # Антиспам
    if not check_spam(f"create_service_{user_id}", "create_service", 3, 300):
        bot.send_message(
            message.chat.id,
            "⏳ Слишком частые запросы. Подождите немного."
        )
        show_main_menu(message.chat.id)
        return
    
    # Проверка, есть ли уже сервис
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM services WHERE user_id = ?", (user_id,))
    existing = c.fetchone()
    
    if existing:
        conn.close()
        bot.send_message(
            message.chat.id,
            "❌ У вас уже есть сервис! Можно создать только один."
        )
        show_main_menu(message.chat.id)
        return
    
    # Создание сервиса (без API ключа до одобрения)
    c.execute("""
        INSERT INTO services (user_id, service_name, is_active, is_approved) 
        VALUES (?, ?, 0, 0)
    """, (user_id, service_name))
    service_id = c.lastrowid
    conn.commit()
    conn.close()
    
    # Отправка запроса админу
    send_approval_request(user_id, service_id, service_name)
    
    bot.send_message(
        message.chat.id,
        "✅ <b>Заявка на создание сервиса отправлена!</b>\n\n"
        f"📝 Название: <code>{escape_html(service_name)}</code>\n\n"
        "⏳ Ожидайте одобрения администратора.",
        parse_mode='HTML'
    )
    
    show_main_menu(message.chat.id)

def send_approval_request(user_id, service_id, service_name):
    """Отправка запроса на одобрение админу"""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    user = c.fetchone()
    conn.close()
    
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("✅ Одобрить", callback_data=f"approve_{service_id}"),
        types.InlineKeyboardButton("❌ Отклонить", callback_data=f"reject_{service_id}")
    )
    
    bot.send_message(
        ADMIN_ID,
        f"🔔 <b>Новая заявка на создание сервиса</b>\n\n"
        f"👤 Пользователь: {escape_html(user['first_name'])}\n"
        f"🆔 ID: <code>{user_id}</code>\n"
        f"📱 Телефон: <code>{escape_html(user['phone_number'])}</code>\n"
        f"📝 Название сервиса: <code>{escape_html(service_name)}</code>\n",
        parse_mode='HTML',
        reply_markup=markup
    )

@bot.callback_query_handler(func=lambda call: call.data.startswith("approve_"))
def callback_approve_service(call):
    """Одобрение сервиса админом"""
    if call.from_user.id != ADMIN_ID:
        bot.answer_callback_query(call.id, "❌ Доступно только админу!")
        return
    
    service_id = int(call.data.split("_")[1])
    
    conn = get_db()
    c = conn.cursor()
    
    # Генерация API ключа и одобрение
    api_key = generate_api_key()
    c.execute("""
        UPDATE services 
        SET is_approved = 1, is_active = 1, api_key = ?
        WHERE service_id = ?
    """, (api_key, service_id))
    
    # Получение информации о сервисе
    c.execute("SELECT * FROM services WHERE service_id = ?", (service_id,))
    service = c.fetchone()
    conn.commit()
    conn.close()
    
    # Уведомление пользователя
    bot.send_message(
        service['user_id'],
        f"🎉 <b>Ваш сервис одобрен!</b>\n\n"
        f"📝 Название: <code>{escape_html(service['service_name'])}</code>\n"
        f"🔐 API ключ: <code>{escape_html(api_key)}</code>\n\n"
        f"✅ Сервис активирован и готов к работе!\n\n"
        f"📖 Документация: https://sms.dreampartners.online/activate/",
        parse_mode='HTML'
    )
    
    # Обновление сообщения админу
    try:
        bot.edit_message_reply_markup(
            call.message.chat.id,
            call.message.message_id,
            reply_markup=None
        )
        bot.send_message(
            call.message.chat.id,
            "✅ <b>Сервис одобрен!</b>",
            parse_mode='HTML',
            reply_to_message_id=call.message.message_id
        )
    except:
        pass
    
    bot.answer_callback_query(call.id, "✅ Сервис одобрен!")

@bot.callback_query_handler(func=lambda call: call.data.startswith("reject_"))
def callback_reject_service(call):
    """Отклонение сервиса админом"""
    if call.from_user.id != ADMIN_ID:
        bot.answer_callback_query(call.id, "❌ Доступно только админу!")
        return
    
    service_id = int(call.data.split("_")[1])
    
    conn = get_db()
    c = conn.cursor()
    
    # Получение информации о сервисе
    c.execute("SELECT * FROM services WHERE service_id = ?", (service_id,))
    service = c.fetchone()
    
    # Удаление сервиса
    c.execute("DELETE FROM services WHERE service_id = ?", (service_id,))
    conn.commit()
    conn.close()
    
    # Уведомление пользователя
    bot.send_message(
        service['user_id'],
        f"❌ <b>Заявка на создание сервиса отклонена</b>\n\n"
        f"📝 Название: <code>{escape_html(service['service_name'])}</code>\n\n"
        f"Вы можете создать новую заявку позже.",
        parse_mode='HTML'
    )
    
    # Обновление сообщения админу
    try:
        bot.edit_message_reply_markup(
            call.message.chat.id,
            call.message.message_id,
            reply_markup=None
        )
        bot.send_message(
            call.message.chat.id,
            "❌ <b>Заявка отклонена!</b>",
            parse_mode='HTML',
            reply_to_message_id=call.message.message_id
        )
    except:
        pass
    
    bot.answer_callback_query(call.id, "❌ Заявка отклонена!")

@bot.callback_query_handler(func=lambda call: call.data == "toggle_service")
def callback_toggle_service(call):
    """Включение/выключение сервиса"""
    user_id = call.from_user.id
    
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM services WHERE user_id = ?", (user_id,))
    service = c.fetchone()
    
    if service and service['is_approved']:
        new_status = 0 if service['is_active'] else 1
        c.execute("UPDATE services SET is_active = ? WHERE user_id = ?", 
                  (new_status, user_id))
        conn.commit()
    
    conn.close()
    
    # Обновление меню
    callback_my_service(call)

@bot.callback_query_handler(func=lambda call: call.data == "regenerate_key")
def callback_regenerate_key(call):
    """Регенерация API ключа"""
    user_id = call.from_user.id
    
    # Антиспам
    if not check_spam(f"regen_key_{user_id}", "regenerate_key", 3, 600):
        bot.answer_callback_query(call.id, "⏳ Слишком часто! Подождите.")
        return
    
    conn = get_db()
    c = conn.cursor()
    
    new_key = generate_api_key()
    c.execute("UPDATE services SET api_key = ? WHERE user_id = ?", (new_key, user_id))
    conn.commit()
    conn.close()
    
    bot.answer_callback_query(call.id, "✅ API ключ обновлен!")
    callback_my_service(call)

@bot.callback_query_handler(func=lambda call: call.data == "delete_service")
def callback_delete_service(call):
    """Удаление сервиса - подтверждение"""
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("✅ Да, удалить", callback_data="delete_confirm"),
        types.InlineKeyboardButton("❌ Отмена", callback_data="my_service")
    )
    
    bot.edit_message_text(
        "⚠️ <b>Удаление сервиса</b>\n\n"
        "Вы уверены? Это действие необратимо!",
        call.message.chat.id,
        call.message.message_id,
        parse_mode='HTML',
        reply_markup=markup
    )

@bot.callback_query_handler(func=lambda call: call.data == "delete_confirm")
def callback_delete_confirm(call):
    """Подтверждение удаления сервиса"""
    user_id = call.from_user.id
    
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM services WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    
    bot.answer_callback_query(call.id, "🗑 Сервис удален")
    callback_my_service(call)

@bot.callback_query_handler(func=lambda call: call.data == "active_codes")
def callback_active_codes(call):
    """Просмотр активных кодов и истории"""
    user_id = call.from_user.id
    
    conn = get_db()
    c = conn.cursor()
    
    # Активные коды (не использованные, не старше 10 минут)
    c.execute("""
        SELECT * FROM activations 
        WHERE user_id = ? AND is_verified = 0 
        AND datetime(created_at) > datetime('now', '-10 minutes')
        ORDER BY created_at DESC
    """, (user_id,))
    active_codes = c.fetchall()
    
    # История кодов (последние 20)
    c.execute("""
        SELECT * FROM activations 
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT 20
    """, (user_id,))
    all_codes = c.fetchall()
    
    conn.close()
    
    # Формируем текст
    text = "📋 <b>Мои коды</b>\n\n"
    
    if not active_codes:
        text += "🔍 <b>Нет активных кодов</b>\n\n"
    else:
        text += f"✅ <b>Активные коды ({len(active_codes)}):</b>\n\n"
        for i, code in enumerate(active_codes, 1):
            # Вычисляем оставшееся время
            created_time = datetime.strptime(code['created_at'], '%Y-%m-%d %H:%M:%S')
            remaining_time = 10 - int((datetime.now() - created_time).total_seconds() / 60)
            remaining_time = max(0, remaining_time)
            
            text += (
                f"🔐 <b>Код #{i}</b>\n"
                f"📱 Номер: <code>{escape_html(code['phone_number'])}</code>\n"
                f"🔑 Код: <code>{escape_html(code['code'])}</code>\n"
                f"🏢 Сервис: {escape_html(code['service_name'])}\n"
                f"⏰ Осталось: {remaining_time} мин\n\n"
            )
    
    # История кодов
    if all_codes:
        text += "📜 <b>История кодов:</b>\n\n"
        for code in all_codes[:10]:  # Показываем последние 10
            status = "✅ Использован" if code['is_verified'] else "⏰ Истек"
            created_time = datetime.strptime(code['created_at'], '%Y-%m-%d %H:%M:%S')
            time_str = created_time.strftime('%d.%m %H:%M')
            
            text += (
                f"• <code>{escape_html(code['code'])}</code> "
                f"({escape_html(code['service_name'])}) "
                f"{status} - {time_str}\n"
            )
        
        if len(all_codes) > 10:
            text += f"\n... и еще {len(all_codes) - 10} кодов\n"
    
    if not active_codes:
        text += "\n💡 <b>Как получить код?</b>\n"
        text += "• Зайдите на сайты наших партнеров\n"
        text += "• Введите свой номер телефона\n"
        text += "• Код придет сюда автоматически!\n\n"
        text += "⏰ <b>Коды действительны 10 минут</b>"
    else:
        text += "\n💡 <b>Совет:</b> Скопируйте код и вставьте на сайте!"
    
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("🔄 Обновить", callback_data="active_codes"))
    markup.add(types.InlineKeyboardButton("🔙 Назад", callback_data="main_menu"))
    
    bot.edit_message_text(
        text,
        call.message.chat.id,
        call.message.message_id,
        parse_mode='HTML',
        reply_markup=markup
    )

@bot.callback_query_handler(func=lambda call: call.data == "help_info")
def callback_help_info(call):
    """Объединенная помощь и инструкции"""
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("🔙 Назад", callback_data="main_menu"))
    
    bot.edit_message_text(
        "❓ <b>Помощь и инструкции</b>\n\n"
        "🔐 <b>Как работает dreamSMS?</b>\n\n"
        "1️⃣ <b>Вы регистрируетесь здесь</b>\n"
        "• Отправляете номер телефона\n"
        "• Получаете подтверждение\n\n"
        "2️⃣ <b>Заходите на сайты наших партнеров</b>\n"
        "• Вводите свой номер телефона\n"
        "• Сайт отправляет запрос через наш сервис\n\n"
        "3️⃣ <b>Код приходит сюда!</b>\n"
        "• Вместо SMS код приходит в Telegram\n"
        "• Копируете код и вставляете на сайте\n\n"
        "✨ <b>Преимущества:</b>\n"
        "• ⚡ Мгновенная доставка\n"
        "• 📱 Все коды в одном месте\n"
        "• 🔒 Безопасность\n"
        "• 💰 Экономия на SMS\n\n"
        "❓ <b>Частые вопросы:</b>\n\n"
        "🔸 <b>Код не приходит?</b>\n"
        "• Проверьте правильность номера\n"
        "• Убедитесь, что сайт использует наш сервис\n"
        "• Не все сайты поддерживают наш сервис\n"
        "• Обратитесь в поддержку\n\n"
        "🔸 <b>Как долго действует код?</b>\n"
        "• Коды действительны 10 минут\n"
        "• После истечения запросите новый\n\n"
        "🔸 <b>Безопасно ли это?</b>\n"
        "• Да, все данные защищены\n"
        "• Коды видны только вам\n"
        "• Мы не храним личную информацию\n\n"
        "📞 <b>Поддержка:</b>\n"
        "🤖 Бот: @dream_smsbot\n"
        "💬 Техподдержка: @dreamcatch_r\n"
        "📖 Документация: https://sms.dreampartners.online/activate/\n\n"
        "💡 <b>Совет:</b> Добавьте бота в избранное!",
        call.message.chat.id,
        call.message.message_id,
        parse_mode='HTML',
        reply_markup=markup,
        disable_web_page_preview=True
    )

# Flask API
@app.route('/', methods=['GET'])
def home():
    """Главная страница"""
    with open('home.html', 'r', encoding='utf-8') as f:
        return f.read()

@app.route('/activate/', methods=['GET'])
def index():
    """Страница с документацией API"""
    with open('index.html', 'r', encoding='utf-8') as f:
        return f.read()

@app.route('/api/sms/send', methods=['POST'])
def api_send_code():
    """API endpoint для отправки кода
    
    POST /api/sms/send
    {
        "api_key": "ваш_апи_ключ",
        "phone": "+79991234567",
        "code": "123456"
    }
    """
    # Получение данных запроса
    data = request.get_json()
    
    if not data:
        return jsonify({"success": False, "error": "Invalid JSON"}), 400
    
    api_key = data.get('api_key')
    phone = data.get('phone')
    code = data.get('code')
    
    if not all([api_key, phone, code]):
        return jsonify({"success": False, "error": "Missing parameters"}), 400
    
    # Проверка API ключа (защита от неавторизованного доступа)
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT s.*, u.user_id, u.phone_number 
        FROM services s
        JOIN users u ON s.user_id = u.user_id
        WHERE s.api_key = ? AND s.is_approved = 1 AND s.is_active = 1
    """, (api_key,))
    service = c.fetchone()
    
    if not service:
        conn.close()
        return jsonify({
            "success": False, 
            "error": "Invalid or inactive API key",
            "message": "Проверьте правильность API ключа и убедитесь, что сервис активен в боте"
        }), 401
    
    # Умная защита от злоупотреблений (высокий лимит для валидных API ключей)
    # После проверки ключа используем более точную идентификацию
    ip = request.remote_addr
    # Используем комбинацию валидного API ключа и IP для идентификации
    # Это позволяет крупным сервисам работать без ограничений
    identifier = f"api_{api_key}_{ip}"
    
    # Высокий лимит с адаптивной защитой для валидных ключей
    if not check_abuse(identifier, "api_send", base_limit=200, period_seconds=60, adaptive=True):
        conn.close()
        return jsonify({
            "success": False, 
            "error": "Too many requests",
            "message": "Превышен лимит запросов. Попробуйте позже."
        }), 429
    
    # Проверка, что номер зарегистрирован в системе (оптимизированный поиск)
    normalized_phone = normalize_phone(phone)
    # Ищем пользователя по нормализованному номеру
    # Загружаем всех пользователей и сравниваем нормализованные номера (оптимально для небольшой БД)
    c.execute("SELECT * FROM users")
    all_users = c.fetchall()
    
    target_user = None
    for u in all_users:
        if normalize_phone(u['phone_number']) == normalized_phone:
            target_user = u
            break
    
    if not target_user:
        conn.close()
        return jsonify({
            "success": False, 
            "error": "Phone not registered",
            "message": "Этот номер телефона не зарегистрирован. Зарегистрируйтесь в Telegram боте @dream_smsbot, отправив этот номер телефона!"
        }), 404
    
    # Сохранение кода
    c.execute("""
        INSERT INTO activations (user_id, phone_number, code, service_name, api_key)
        VALUES (?, ?, ?, ?, ?)
    """, (target_user['user_id'], phone, code, service['service_name'], api_key))
    
    conn.commit()
    conn.close()
    
    # Отправка кода в Telegram
    try:
        bot.send_message(
            target_user['user_id'],
            f"🔐 <b>Новый код активации!</b>\n\n"
            f"📱 <b>Номер:</b> <code>{escape_html(phone)}</code>\n"
            f"🔑 <b>Код:</b> <code>{escape_html(code)}</code>\n"
            f"🏢 <b>Сервис:</b> {escape_html(service['service_name'])}\n\n"
            f"⏰ <b>Код действителен 10 минут</b>\n\n"
            f"💡 <b>Что делать:</b>\n"
            f"• Скопируйте код выше\n"
            f"• Вставьте его на сайте\n"
            f"• Готово! 🎉",
            parse_mode='HTML'
        )
    except Exception as e:
        print(f"Error sending message: {e}")
        return jsonify({"success": False, "error": "Failed to send message"}), 500
    
    return jsonify({"success": True, "message": "Code sent successfully"})

@app.route('/api/sms/verify', methods=['POST'])
def api_verify_code():
    """API endpoint для проверки кода и получения данных пользователя
    
    POST /api/sms/verify
    {
        "phone": "+79991234567",
        "code": "123456",
        "api_key": "ваш_апи_ключ" (опционально - для получения данных пользователя)
    }
    
    Если api_key предоставлен и совпадает с ключом отправителя кода,
    возвращаются данные пользователя для регистрации в вашем сервисе.
    """
    data = request.get_json()
    
    if not data:
        return jsonify({"success": False, "error": "Invalid JSON"}), 400
    
    phone = data.get('phone')
    code = data.get('code')
    api_key = data.get('api_key')  # Опциональный параметр
    
    if not all([phone, code]):
        return jsonify({"success": False, "error": "Missing parameters"}), 400
    
    conn = get_db()
    c = conn.cursor()
    
    # Нормализуем входящий номер
    normalized_phone = normalize_phone(phone)
    
    # Поиск кода - получаем все активные коды и ищем по нормализованному номеру
    c.execute("""
        SELECT a.*, u.user_id, u.username, u.first_name, u.phone_number
        FROM activations a
        JOIN users u ON a.user_id = u.user_id
        WHERE a.code = ? AND a.is_verified = 0
        AND datetime(a.created_at) > datetime('now', '-10 minutes')
        ORDER BY a.created_at DESC
    """, (code,))
    
    all_activations = c.fetchall()
    
    # Ищем активацию с нормализованным номером
    activation = None
    for act in all_activations:
        if normalize_phone(act['phone_number']) == normalized_phone:
            activation = act
            break
    
    if not activation:
        conn.close()
        return jsonify({"success": False, "error": "Invalid or expired code"}), 404
    
    # Отметка кода как использованного
    c.execute("UPDATE activations SET is_verified = 1 WHERE activation_id = ?", 
              (activation['activation_id'],))
    conn.commit()
    
    response = {
        "success": True, 
        "message": "Code verified successfully"
    }
    
    # Если предоставлен API ключ, проверяем права и возвращаем данные пользователя
    if api_key:
        # Проверка, что этот API ключ отправлял код
        if activation['api_key'] == api_key or activation['api_key'] == 'demo':
            # Возвращаем данные пользователя для регистрации
            response["user_data"] = {
                "user_id": activation['user_id'],
                "phone": activation['phone_number'],
                "username": activation['username'] if activation['username'] else None,
                "first_name": activation['first_name'] if activation['first_name'] else None,
                "telegram_username": activation['username'] if activation['username'] else None
            }
        else:
            # API ключ не совпадает - нет доступа к данным
            response["user_data"] = None
            response["warning"] = "API key mismatch - user data not available"
    
    conn.close()
    return jsonify(response)

@app.route('/api/sms/status', methods=['GET'])
def api_status():
    """Проверка статуса API"""
    return jsonify({
        "success": True,
        "service": "dreamSMS",
        "status": "online",
        "version": "2.0"
    })

@app.route('/api/user/by-telegram-id', methods=['POST'])
def api_user_by_telegram_id():
    """Получение пользователя по Telegram user_id"""
    data = request.get_json()
    
    if not data:
        return jsonify({"success": False, "error": "Invalid JSON"}), 400
    
    telegram_user_id = data.get('telegram_user_id')
    
    if not telegram_user_id:
        return jsonify({"success": False, "error": "telegram_user_id required"}), 400
    
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id = ?", (telegram_user_id,))
    user = c.fetchone()
    conn.close()
    
    if not user:
        return jsonify({"success": False, "error": "User not found"}), 404
    
    return jsonify({
        "success": True,
        "user_id": user['user_id'],
        "phone_number": user['phone_number'],
        "username": user['username'],
        "first_name": user['first_name']
    })

@app.route('/api/sms/get-avatar', methods=['POST', 'OPTIONS'])
def api_get_avatar():
    """Получение аватара пользователя по номеру телефона"""
    if request.method == 'OPTIONS':
        response = make_response()
        response.headers.add('Access-Control-Allow-Origin', '*')
        response.headers.add('Access-Control-Allow-Headers', 'Content-Type, X-API-Key')
        response.headers.add('Access-Control-Allow-Methods', 'POST, OPTIONS')
        return response
    
    try:
        # Проверка API ключа (опционально, если передан)
        api_key = request.headers.get('X-API-Key') or (request.json.get('api_key') if request.json else None)
        
        data = request.json
        if not data:
            response = jsonify({"success": False, "error": "Invalid request"})
            response.headers.add('Access-Control-Allow-Origin', '*')
            return response, 400
        
        phone = data.get('phone', '').strip()
        if not phone:
            response = jsonify({"success": False, "error": "Phone number required"})
            response.headers.add('Access-Control-Allow-Origin', '*')
            return response, 400
        
        # Нормализация номера
        phone_cleaned = phone.replace(' ', '').replace('-', '').replace('(', '').replace(')', '')
        digits_only = ''.join(filter(str.isdigit, phone_cleaned))
        
        if phone_cleaned.startswith('+') and len(digits_only) >= 10:
            phone_normalized = phone_cleaned
        elif len(digits_only) == 11 and (digits_only.startswith('7') or digits_only.startswith('8')):
            phone_normalized = '+7' + digits_only[1:]
        elif len(digits_only) == 10 and digits_only.startswith('9'):
            phone_normalized = '+7' + digits_only
        else:
            phone_normalized = phone_cleaned
        
        # Ищем пользователя в БД
        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        c = conn.cursor()
        
        user = c.execute(
            'SELECT user_id, avatar_file_id, username FROM users WHERE phone_number = ?',
            (phone_normalized,)
        ).fetchone()
        
        if not user:
            conn.close()
            response = jsonify({"success": False, "error": "Пользователь не найден. Убедитесь, что вы зарегистрированы в боте @dream_smsbot"})
            response.headers.add('Access-Control-Allow-Origin', '*')
            return response, 404
        
        avatar_file_id = user['avatar_file_id']
        username = user['username'] if user['username'] else None
        
        # Если file_id нет в БД, получаем его из Telegram
        if not avatar_file_id:
            try:
                user_info = bot.get_chat(user['user_id'])
                if hasattr(user_info, 'photo') and user_info.photo:
                    avatar_file_id = user_info.photo.big_file_id
                    # Сохраняем file_id в БД
                    c.execute(
                        'UPDATE users SET avatar_file_id = ? WHERE user_id = ?',
                        (avatar_file_id, user['user_id'])
                    )
                    conn.commit()
            except Exception as e:
                print(f"Error getting avatar file_id: {e}")
        
        conn.close()
        
        # Генерируем URL для получения аватара через Telegram API
        avatar_url = None
        if avatar_file_id:
            try:
                file_info = bot.get_file(avatar_file_id)
                avatar_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_info.file_path}"
            except Exception as e:
                print(f"Error getting file path: {e}")
        
        response = jsonify({
            "success": True,
            "avatar_url": avatar_url,
            "username": username
        })
        response.headers.add('Access-Control-Allow-Origin', '*')
        return response
            
    except Exception as e:
        print(f"Get avatar error: {e}")
        import traceback
        traceback.print_exc()
        response = jsonify({"success": False, "error": f"Внутренняя ошибка сервера: {str(e)}"})
        response.headers.add('Access-Control-Allow-Origin', '*')
        return response, 500

@app.route('/api/sms/demo/send', methods=['POST'])
def api_demo_send():
    """DEMO endpoint для тестирования (без API ключа)
    
    POST /api/sms/demo/send
    {
        "phone": "+79991234567"
    }
    """
    # Антиспам
    ip = request.remote_addr
    if not check_spam(f"demo_{ip}", "demo_send", 10, 60):
        return jsonify({"success": False, "error": "Too many requests"}), 429
    
    data = request.get_json()
    
    if not data:
        return jsonify({"success": False, "error": "Invalid JSON"}), 400
    
    phone = data.get('phone')
    
    if not phone:
        return jsonify({"success": False, "error": "Phone number required"}), 400
    
    # Поиск пользователя с этим номером (нормализованный поиск)
    conn = get_db()
    c = conn.cursor()
    
    # Нормализуем входящий номер
    normalized_phone = normalize_phone(phone)
    
    # Поиск пользователя по нормализованному номеру
    c.execute("SELECT * FROM users")
    all_users = c.fetchall()
    
    user = None
    for u in all_users:
        if normalize_phone(u['phone_number']) == normalized_phone:
            user = u
            break
    
    if not user:
        conn.close()
        return jsonify({
            "success": False, 
            "error": "Phone not registered",
            "message": "Сначала зарегистрируйтесь в Telegram боте @dream_smsbot, отправив этот номер телефона!"
        }), 404
    
    # Генерация кода
    code = generate_code()
    
    # Сохранение кода
    c.execute("""
        INSERT INTO activations (user_id, phone_number, code, service_name, api_key)
        VALUES (?, ?, ?, ?, ?)
    """, (user['user_id'], phone, code, "dreamSMS Demo", "demo"))
    
    conn.commit()
    conn.close()
    
    # Отправка кода в Telegram
    try:
        bot.send_message(
            user['user_id'],
            f"🔐 <b>Тестовый код активации!</b>\n\n"
            f"📱 <b>Номер:</b> <code>{escape_html(phone)}</code>\n"
            f"🔑 <b>Код:</b> <code>{escape_html(code)}</code>\n"
            f"🏢 <b>Сервис:</b> dreamSMS Demo\n\n"
            f"⏰ <b>Код действителен 10 минут</b>\n\n"
            f"💡 <b>Это тестовый код!</b>\n"
            f"• Проверьте работу сервиса\n"
            f"• Скопируйте код и вставьте на сайте\n"
            f"• Готово! 🎉",
            parse_mode='HTML'
        )
        return jsonify({
            "success": True, 
            "message": "Demo code sent! Check your Telegram bot."
        })
    except Exception as e:
        print(f"Error sending demo message: {e}")
        return jsonify({
            "success": False, 
            "error": "Failed to send message to Telegram"
        }), 500

# Удален endpoint для локальных аватаров - теперь используем Telegram API

# Запуск
def run_bot():
    """Запуск бота в отдельном потоке. Никогда не завершается."""
    print("Запуск Telegram бота...")
    while True:
        try:
            bot.get_me()
            try:
                bot.remove_webhook()
            except Exception:
                pass
            bot.infinity_polling(none_stop=True, timeout=30, long_polling_timeout=25)
        except KeyboardInterrupt:
            print("Получен KeyboardInterrupt, продолжаю работу")
            time.sleep(5)
            continue
        except Exception as exc:
            print(f"Ошибка polling: {exc!r}")
            time.sleep(10)
            continue

# ==================== ADMIN PANEL ROUTES ====================

@app.route('/admin')
@admin_required
def admin_dashboard():
    """Главная страница админки"""
    return render_template('admin_dashboard.html')

@app.route('/admin/login')
def admin_login():
    """Страница входа в админку"""
    if session.get('authenticated') and session.get('telegram_id') == ALLOWED_TELEGRAM_ID:
        return redirect(url_for('admin_dashboard'))
    
    return render_template('admin_login.html', 
                         dreamid_auth_url=DREAMID_AUTH_URL,
                         client_id=DREAMID_CLIENT_ID)

@app.route('/admin/auth/callback')
def admin_auth_callback():
    """Callback от DreamID SSO"""
    code = request.args.get('code')
    
    if not code:
        return redirect(url_for('admin_login'))
    
    try:
        token_url = f"{DREAMID_AUTH_URL}/oauth/token"
        response = requests.post(token_url, json={
            'client_id': DREAMID_CLIENT_ID,
            'client_secret': DREAMID_CLIENT_SECRET,
            'code': code,
            'grant_type': 'authorization_code'
        }, timeout=10)
        
        if response.status_code == 200:
            data = response.json()
            access_token = data.get('access_token')
            
            user_url = f"{DREAMID_AUTH_URL}/api/user"
            user_response = requests.get(user_url, headers={
                'Authorization': f'Bearer {access_token}'
            }, timeout=10)
            
            if user_response.status_code == 200:
                user_data = user_response.json()
                username = user_data.get('username')
                telegram_id = user_data.get('telegram_id')
                
                # СТРОГАЯ ПРОВЕРКА: только по Telegram ID
                if telegram_id == ALLOWED_TELEGRAM_ID:
                    session['authenticated'] = True
                    session['username'] = username or 'admin'
                    session['telegram_id'] = telegram_id
                    session['user_data'] = user_data
                    return redirect(url_for('admin_dashboard'))
                else:
                    return render_template('admin_login.html', 
                                         error=f'Доступ запрещен. Только для Telegram ID: {ALLOWED_TELEGRAM_ID}',
                                         dreamid_auth_url=DREAMID_AUTH_URL,
                                         client_id=DREAMID_CLIENT_ID)
    except Exception as e:
        print(f"Ошибка авторизации: {e}")
        return render_template('admin_login.html', 
                             error='Ошибка авторизации',
                             dreamid_auth_url=DREAMID_AUTH_URL,
                             client_id=DREAMID_CLIENT_ID)
    
    return redirect(url_for('admin_login'))

@app.route('/admin/logout')
def admin_logout():
    """Выход из админки"""
    session.clear()
    return redirect(url_for('admin_login'))

# Admin API endpoints
@app.route('/api/admin/stats')
@admin_required
def api_admin_stats():
    """Статистика для админки"""
    conn = get_db()
    c = conn.cursor()
    
    c.execute("SELECT COUNT(*) as count FROM users")
    total_users = c.fetchone()['count']
    
    c.execute("SELECT COUNT(*) as count FROM services WHERE is_active = 1")
    active_services = c.fetchone()['count']
    
    c.execute("SELECT COUNT(*) as count FROM services WHERE is_approved = 1")
    approved_services = c.fetchone()['count']
    
    c.execute("SELECT COUNT(*) as count FROM activations")
    total_activations = c.fetchone()['count']
    
    c.execute("""
        SELECT COUNT(*) as count FROM activations 
        WHERE datetime(created_at) > datetime('now', '-24 hours')
    """)
    activations_24h = c.fetchone()['count']
    
    conn.close()
    
    return jsonify({
        'total_users': total_users,
        'active_services': active_services,
        'approved_services': approved_services,
        'total_activations': total_activations,
        'activations_24h': activations_24h
    })

@app.route('/api/admin/users')
@admin_required
def api_admin_users():
    """Список пользователей"""
    conn = get_db()
    c = conn.cursor()
    
    c.execute("""
        SELECT u.*, 
               COUNT(DISTINCT s.service_id) as services_count,
               COUNT(DISTINCT a.activation_id) as activations_count
        FROM users u
        LEFT JOIN services s ON u.user_id = s.user_id
        LEFT JOIN activations a ON u.user_id = a.user_id
        GROUP BY u.user_id
        ORDER BY u.registered_at DESC
    """)
    
    users = []
    for row in c.fetchall():
        users.append({
            'user_id': row['user_id'],
            'phone_number': row['phone_number'],
            'username': row['username'],
            'first_name': row['first_name'],
            'registered_at': row['registered_at'],
            'services_count': row['services_count'],
            'activations_count': row['activations_count']
        })
    
    conn.close()
    return jsonify({'users': users})

@app.route('/api/admin/services')
@admin_required
def api_admin_services():
    """Список сервисов"""
    conn = get_db()
    c = conn.cursor()
    
    c.execute("""
        SELECT s.*, u.phone_number, u.username, u.first_name,
               COUNT(a.activation_id) as activations_count
        FROM services s
        LEFT JOIN users u ON s.user_id = u.user_id
        LEFT JOIN activations a ON s.api_key = a.api_key
        GROUP BY s.service_id
        ORDER BY s.created_at DESC
    """)
    
    services = []
    for row in c.fetchall():
        services.append({
            'service_id': row['service_id'],
            'user_id': row['user_id'],
            'service_name': row['service_name'],
            'api_key': row['api_key'] if row['api_key'] else '',
            'is_active': row['is_active'],
            'is_approved': row['is_approved'],
            'created_at': row['created_at'],
            'phone_number': row['phone_number'],
            'username': row['username'],
            'first_name': row['first_name'],
            'activations_count': row['activations_count']
        })
    
    conn.close()
    return jsonify({'services': services})

@app.route('/api/admin/services/<int:service_id>', methods=['PUT'])
@admin_required
def api_admin_update_service(service_id):
    """Обновление сервиса"""
    data = request.json
    conn = get_db()
    c = conn.cursor()
    
    updates = []
    params = []
    
    if 'is_active' in data:
        updates.append('is_active = ?')
        params.append(1 if data['is_active'] else 0)
    
    if 'is_approved' in data:
        updates.append('is_approved = ?')
        params.append(1 if data['is_approved'] else 0)
    
    if 'service_name' in data:
        updates.append('service_name = ?')
        params.append(data['service_name'])
    
    if updates:
        params.append(service_id)
        query = f"UPDATE services SET {', '.join(updates)} WHERE service_id = ?"
        c.execute(query, params)
        conn.commit()
    
    conn.close()
    return jsonify({'success': True})

@app.route('/api/admin/services/<int:service_id>', methods=['DELETE'])
@admin_required
def api_admin_delete_service(service_id):
    """Удаление сервиса"""
    conn = get_db()
    c = conn.cursor()
    c.execute('DELETE FROM services WHERE service_id = ?', (service_id,))
    conn.commit()
    conn.close()
    return jsonify({'success': True})

@app.route('/api/admin/services', methods=['POST'])
@admin_required
def api_admin_create_service():
    """Создание нового сервиса"""
    data = request.json
    user_id = data.get('user_id')
    service_name = data.get('service_name')
    
    if not user_id or not service_name:
        return jsonify({'error': 'user_id и service_name обязательны'}), 400
    
    api_key = generate_api_key()
    
    conn = get_db()
    c = conn.cursor()
    
    try:
        c.execute("""
            INSERT INTO services (user_id, service_name, api_key, is_active, is_approved)
            VALUES (?, ?, ?, 1, 1)
        """, (user_id, service_name, api_key))
        conn.commit()
        service_id = c.lastrowid
        conn.close()
        
        return jsonify({
            'success': True,
            'service_id': service_id,
            'api_key': api_key
        })
    except Exception as e:
        conn.close()
        return jsonify({'error': str(e)}), 500

@app.route('/api/admin/services/<int:service_id>/regenerate-key', methods=['POST'])
@admin_required
def api_admin_regenerate_key(service_id):
    """Перегенерация API ключа"""
    new_api_key = generate_api_key()
    
    conn = get_db()
    c = conn.cursor()
    c.execute('UPDATE services SET api_key = ? WHERE service_id = ?', (new_api_key, service_id))
    conn.commit()
    conn.close()
    
    return jsonify({'success': True, 'api_key': new_api_key})

@app.route('/api/admin/activations')
@admin_required
def api_admin_activations():
    """Список активаций"""
    limit = request.args.get('limit', 100, type=int)
    
    conn = get_db()
    c = conn.cursor()
    
    c.execute("""
        SELECT a.*, u.phone_number, u.username, u.first_name
        FROM activations a
        LEFT JOIN users u ON a.user_id = u.user_id
        ORDER BY a.created_at DESC
        LIMIT ?
    """, (limit,))
    
    activations = []
    for row in c.fetchall():
        activations.append({
            'activation_id': row['activation_id'],
            'user_id': row['user_id'],
            'phone_number': row['phone_number'],
            'code': row['code'],
            'service_name': row['service_name'],
            'api_key': row['api_key'],
            'created_at': row['created_at'],
            'is_verified': row['is_verified'],
            'username': row['username'],
            'first_name': row['first_name']
        })
    
    conn.close()
    return jsonify({'activations': activations})

# ==================== END ADMIN PANEL ROUTES ====================

def run_flask():
    """Запуск Flask сервера"""
    print(f"🌐 Запуск Flask сервера на порту {FLASK_PORT}...")
    print(f"⚠️  Development server - для production используйте gunicorn или uwsgi")
    app.run(host='0.0.0.0', port=FLASK_PORT, debug=False, threaded=True)

if __name__ == '__main__':
    print("=" * 50)
    print("🌟 dreamSMS - Сервис активации")
    print("=" * 50)
    
    # Инициализация БД
    print("💾 Инициализация базы данных...")
    init_db()
    
    # Запуск бота в отдельном потоке
    bot_thread = threading.Thread(target=run_bot, daemon=True)
    bot_thread.start()
    
    # Запуск Flask в главном потоке
    run_flask()

