# dreamSMS Admin Panel - Инструкция по установке

## ✅ Обновлено: Админка интегрирована в основной сервис!

Админ-панель теперь работает на **`sms.dreampartners.online/admin`** - никаких отдельных сервисов!

**URL:** `https://sms.dreampartners.online/admin`  
**Порт:** `5026` (тот же что и основной SMS сервис)  
**Доступ:** Только для администратора (Telegram ID: 669994046, username: dreamcatch_r)

## 🎯 Что было сделано

1. ✅ Админка интегрирована в `bot.py` (основной Flask сервер)
2. ✅ DreamID клиент зарегистрирован с `client_secret`: `[REDACTED]`
3. ✅ Nginx настроен для `/admin` и `/api/admin/` роутов
4. ✅ Шаблоны созданы в `templates/`
5. ✅ Flask-Session добавлена в `requirements.txt`

## 🚀 Установка на сервере

### 1. Обновите зависимости

```bash
cd /home/dream/projects/sms
pip3 install Flask-Session
```

### 2. Перезапустите SMS сервис

```bash
sudo systemctl restart sms
```

### 3. Проверьте nginx конфигурацию

```bash
sudo nginx -t
sudo systemctl reload nginx
```

### 4. Зарегистрируйте клиента в DreamID (если еще не сделано)

Клиент уже зарегистрирован с данными:
- **Client ID:** `sms_admin`
- **Client Secret:** `[REDACTED]`
- **Redirect URI:** `https://sms.dreampartners.online/admin/auth/callback`

Если нужно перерегистрировать:

```bash
cd /home/dream/projects/auth
python3 << 'EOF'
from app import app, db, OAuth2Client
import secrets

with app.app_context():
    client = OAuth2Client.query.filter_by(client_id='sms_admin').first()
    if client:
        print(f"Клиент существует: {client.client_id}")
        print(f"Secret: {client.client_secret}")
    else:
        new_client = OAuth2Client(
            client_id='sms_admin',
            client_secret='[REDACTED]',
            client_name='dreamSMS Admin Panel',
            redirect_uri='https://sms.dreampartners.online/admin/auth/callback'
        )
        db.session.add(new_client)
        db.session.commit()
        print("✅ Клиент создан!")
EOF
```

## 🌐 Доступ к админке

1. Откройте: `https://sms.dreampartners.online/admin`
2. Нажмите "Войти через DreamID"
3. Авторизуйтесь с аккаунтом `dreamcatch_r`
4. Готово! 🎉

## 📋 Возможности админки

### Статистика
- 👥 Всего пользователей
- 🚀 Активных проектов
- ✅ Одобренных проектов
- 📊 Активаций за 24 часа

### Управление проектами
- ➕ Создание новых проектов для пользователей
- 🔑 Просмотр и копирование API ключей
- 🔄 Перегенерация токенов
- ▶️⏸️ Активация/деактивация проектов
- 🗑️ Удаление проектов

### Пользователи
- Просмотр всех зарегистрированных пользователей
- Статистика по проектам и активациям
- Контактные данные (телефон, username)

### Активации
- Мониторинг последних 100 активаций
- Просмотр кодов и статусов
- Информация о пользователях и сервисах

## 🔧 Управление сервисом

```bash
# Перезапуск SMS сервиса (включает админку)
sudo systemctl restart sms

# Статус
sudo systemctl status sms

# Логи
sudo journalctl -u sms -f
```

## 🛠️ Типичные задачи

### Создать новый проект

1. Откройте `https://sms.dreampartners.online/admin`
2. Вкладка "🚀 Проекты"
3. Нажмите "+ Создать проект"
4. Введите Telegram ID пользователя
5. Введите название проекта
6. Скопируйте API ключ

### Перегенерировать токен

1. Найдите проект в списке
2. Нажмите 🔄 (Перегенерация)
3. Подтвердите действие
4. Скопируйте новый токен

### Посмотреть активность

1. Вкладка "📋 Активации"
2. Просмотр последних 100 активаций в реальном времени

## 🔒 Безопасность

- ✅ Авторизация только через DreamID SSO
- ✅ Проверка Telegram ID (669994046)
- ✅ Проверка username (dreamcatch_r)
- ✅ Все через HTTPS
- ✅ Сессии с автоматическим истечением (1 час)
- ✅ Интегрировано в основной сервис - нет дополнительных портов

## 📁 Структура файлов

```
/home/dream/projects/sms/
├── bot.py                          # Основной файл (бот + API + админка)
├── templates/
│   ├── admin_login.html           # Страница входа
│   └── admin_dashboard.html       # Панель управления
├── admin_sessions/                # Сессии админки
├── dreamsms.db                    # База данных
└── requirements.txt               # Зависимости (включая Flask-Session)
```

## ❌ Удалите старые файлы (если создавали)

```bash
cd /home/dream/projects/sms
rm -f admin.py
rm -f sms-admin.service
rm -f .env.admin
rm -f register_sms_admin_client.py
```

## 🐛 Troubleshooting

### Ошибка "Доступ запрещен"

Убедитесь:
1. Вы авторизованы с аккаунтом `dreamcatch_r`
2. Ваш Telegram ID = 669994046
3. В DreamID правильный redirect URI: `https://sms.dreampartners.online/admin/auth/callback`

### Ошибка 404 на /admin

```bash
# Проверьте что сервис запущен
sudo systemctl status sms

# Проверьте логи
sudo journalctl -u sms -n 50

# Перезапустите
sudo systemctl restart sms
```

### Nginx 502 Bad Gateway

```bash
# Проверьте порт
sudo netstat -tlnp | grep 5026

# Проверьте логи nginx
sudo tail -f /var/log/nginx/error.log

# Проверьте логи сервиса
sudo journalctl -u sms -f
```

### Сессии не работают

```bash
# Проверьте директорию сессий
ls -la /home/dream/projects/sms/admin_sessions/

# Если нет - создайте
mkdir -p /home/dream/projects/sms/admin_sessions
chown dream:dream /home/dream/projects/sms/admin_sessions
```

## 🎉 Готово!

Админка полностью интегрирована в основной SMS сервис. Никаких дополнительных сервисов, портов или поддоменов!

**Доступ:** `https://sms.dreampartners.online/admin`

---

**Примечание:** Client secret уже прописан в коде `bot.py` (строка 49), поэтому переменные окружения не нужны.
