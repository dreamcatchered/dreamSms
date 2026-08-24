# dreamSMS API Reference

Personal API key: `YOUR_API_KEY` (issued in the bot)

- Telegram bot: [@dream_smsbot](https://t.me/dream_smsbot)
- Live docs: <https://sms.dreampartners.online/activate/>
- Support: [@dreamcatch_r](https://t.me/dreamcatch_r)

## Quick start

1. Register in the [@dream_smsbot](https://t.me/dream_smsbot) bot by sending your phone number
2. Create a service via the bot ("🔑 My service" button)
3. Wait for administrator approval
4. Get your API key from the bot
5. Use the API to deliver activation codes

---

## POST `/api/sms/send` — send a code

`https://sms.dreampartners.online/api/sms/send`

Request body (JSON):

```json
{
    "api_key": "your_api_key_from_the_bot",
    "phone": "+79991234567",
    "code": "123456"
}
```

> **Important**
> - The phone number must match the one used at registration (digits only)
> - Format does not matter: `+7`, `8`, `(123)`, dashes — all work the same
> - The code must be a string (usually 4–6 digits)
> - Take the API key from the bot after your service is approved

Success response:

```json
{
    "success": true,
    "message": "Code sent successfully"
}
```

The code is delivered to the user via the Telegram bot.

---

## POST `/api/sms/verify` — verify a code

`https://sms.dreampartners.online/api/sms/verify`

Simple check (no user data returned):

```json
{
    "phone": "+79991234567",
    "code": "123456"
}
```

With user data retrieval:

```json
{
    "phone": "+79991234567",
    "code": "123456",
    "api_key": "your_api_key"
}
```

> **Security**
> - `api_key` must match the one that sent the code
> - User data is only available to the sender of the code
> - This protects users from lookup attacks through foreign codes

Success response (without `api_key`):

```json
{
    "success": true,
    "message": "Code verified successfully"
}
```

Success response (with `api_key` and permission):

```json
{
    "success": true,
    "message": "Code verified successfully",
    "user_data": {
        "user_id": 123456789,
        "phone": "+79991234567",
        "username": "ivan_ivanov",
        "first_name": "Иван"
    }
}
```

---

## Errors

| HTTP | Body |
| :--- | :--- |
| 400 | `{"success": false, "error": "Missing parameters"}` |
| 401 | `{"success": false, "error": "Invalid or inactive API key"}` |
| 403 | `{"success": false, "error": "Phone number mismatch. Register with this number first."}` |
| 429 | `{"success": false, "error": "Too many requests"}` |

---

## Code examples

### Python

```python
import requests
import random

API_KEY = "your_api_key"
BASE_URL = "https://sms.dreampartners.online/api/sms"

def send_code(phone, code):
    """Send a code to Telegram"""
    response = requests.post(f"{BASE_URL}/send", json={
        "api_key": API_KEY,
        "phone": phone,
        "code": code
    })
    return response.json()

def verify_and_get_user(phone, code):
    """Verify a code and get the user's data"""
    response = requests.post(f"{BASE_URL}/verify", json={
        "phone": phone,
        "code": code,
        "api_key": API_KEY  # to receive user data
    })
    return response.json()

# Example: registration via Telegram
def register_user_via_telegram(phone):
    # 1. Generate and send a code
    code = str(random.randint(100000, 999999))
    result = send_code(phone, code)

    if not result["success"]:
        return {"error": result["error"]}

    # 2. The user receives the code in Telegram and enters it on your site
    user_code = input("Enter the code from Telegram: ")

    # 3. Verify the code and get the user's data
    verify_result = verify_and_get_user(phone, user_code)

    if verify_result["success"] and "user_data" in verify_result:
        user = verify_result["user_data"]
        print(f"User registered:")
        print(f"  ID: {user['user_id']}")
        print(f"  Name: {user['first_name']}")
        print(f"  Username: @{user['username']}")
        print(f"  Phone: {user['phone']}")

        # Create the user in your own DB here
        return user
    else:
        return {"error": "Invalid code"}

# Usage:
# user = register_user_via_telegram("+79991234567")
```

### JavaScript (Node.js)

```javascript
const axios = require('axios');

const API_KEY = 'your_api_key';
const BASE_URL = 'https://sms.dreampartners.online/api/sms';

async function sendCode(phone, code) {
    try {
        const response = await axios.post(`${BASE_URL}/send`, {
            api_key: API_KEY,
            phone: phone,
            code: code
        });
        return response.data;
    } catch (error) {
        console.error('Error:', error.response.data);
        return null;
    }
}

async function verifyAndGetUser(phone, code) {
    try {
        const response = await axios.post(`${BASE_URL}/verify`, {
            phone: phone,
            code: code,
            api_key: API_KEY  // to receive user data
        });
        return response.data;
    } catch (error) {
        console.error('Error:', error.response.data);
        return null;
    }
}

// Example: registration via Telegram
async function registerUserViaTelegram(phone, userEnteredCode) {
    // 1. Generate and send a code
    const code = Math.floor(100000 + Math.random() * 900000).toString();
    const sendResult = await sendCode(phone, code);

    if (!sendResult || !sendResult.success) {
        return { error: 'Failed to send the code' };
    }

    // 2. The user enters the code on your site (userEnteredCode)

    // 3. Verify the code and get the user's data
    const verifyResult = await verifyAndGetUser(phone, userEnteredCode);

    if (verifyResult && verifyResult.success && verifyResult.user_data) {
        const user = verifyResult.user_data;
        console.log('User registered:', user);

        // Create the user in your own DB here

        return user;
    } else {
        return { error: 'Invalid code' };
    }
}

// Usage:
// registerUserViaTelegram('+79991234567', '123456')
//     .then(user => console.log(user));
```

### PHP

```php
<?php
$api_key = 'your_api_key';
$api_url = 'https://sms.dreampartners.online/api/sms/send';

function sendCode($phone, $code) {
    global $api_key, $api_url;

    $data = array(
        'api_key' => $api_key,
        'phone' => $phone,
        'code' => $code
    );

    $options = array(
        'http' => array(
            'header'  => "Content-type: application/json\r\n",
            'method'  => 'POST',
            'content' => json_encode($data)
        )
    );

    $context = stream_context_create($options);
    $result = file_get_contents($api_url, false, $context);

    return json_decode($result, true);
}

// Usage:
$result = sendCode('+79991234567', '123456');
if ($result['success']) {
    echo "Code sent!";
} else {
    echo "Error: " . $result['error'];
}
?>
```

### cURL

```bash
curl -X POST https://sms.dreampartners.online/api/sms/send \
  -H "Content-Type: application/json" \
  -d '{
    "api_key": "your_api_key",
    "phone": "+79991234567",
    "code": "123456"
  }'
```

---

## Service management

All management is done via the Telegram bot:

- enable / disable the service
- rotate the API key (if compromised)
- delete the service
- view active codes

## Security

1. Keep your API key safe (environment variables, configs)
2. Never publish the API key in source code
3. Use HTTPS for all requests
4. If the key is compromised — rotate it in the bot

## Limits

- Smart protection: adaptive limits for large services (up to 2000+ requests per minute)
- Codes are valid for 10 minutes
- 1 service per user
- Protection triggers only on suspicious activity

## Use cases

### Scenario 1: Simple phone verification

1. The user enters their number on your site
2. You generate a code and send it via the API
3. The user receives the code in Telegram
4. They enter the code on your site
5. You verify the code via `/api/sms/verify`
6. The phone number is confirmed!

### Scenario 2: Registration via Telegram ("OAuth-like")

1. The user clicks "Sign in with Telegram" on your site
2. You ask for a phone number
3. You send a code via the API to that number
4. The user receives the code in the Telegram bot and enters it on your site
5. You verify the code via `/api/sms/verify` **with your API key**
6. You receive the user's data (name, username, phone)
7. Automatically register / sign in the user!

It's like OAuth, but through a Telegram bot.

## Troubleshooting

If something doesn't work:

1. Check the API status: `GET https://sms.dreampartners.online/api/sms/status`
2. Make sure the service is enabled in the [@dream_smsbot](https://t.me/dream_smsbot) bot
3. Double-check the phone number and API key
4. Contact support: [@dreamcatch_r](https://t.me/dreamcatch_r)

---

# Справочник API dreamSMS (Русская версия)

Личный API-ключ: `YOUR_API_KEY` (выдаётся в боте)

- Telegram-бот: [@dream_smsbot](https://t.me/dream_smsbot)
- Онлайн-документация: <https://sms.dreampartners.online/activate/>
- Поддержка: [@dreamcatch_r](https://t.me/dreamcatch_r)

## Быстрый старт

1. Зарегистрируйтесь в Telegram-боте [@dream_smsbot](https://t.me/dream_smsbot), отправив свой номер
2. Создайте сервис через бот (кнопка «🔑 Мой сервис»)
3. Дождитесь одобрения администратором
4. Получите API-ключ в боте
5. Используйте API для отправки кодов активации

---

## POST `/api/sms/send` — отправка кода

`https://sms.dreampartners.online/api/sms/send`

Тело запроса (JSON):

```json
{
    "api_key": "ваш_апи_ключ_из_бота",
    "phone": "+79991234567",
    "code": "123456"
}
```

> **Важно**
> - Номер телефона должен совпадать с тем, что при регистрации (цифры)
> - Формат не важен: `+7`, `8`, `(123)`, дефисы — всё работает одинаково
> - Код должен быть строкой (обычно 4–6 цифр)
> - API-ключ берите из бота после одобрения сервиса

Успешный ответ:

```json
{
    "success": true,
    "message": "Code sent successfully"
}
```

Код будет отправлен пользователю в Telegram-бот.

---

## POST `/api/sms/verify` — проверка кода

`https://sms.dreampartners.online/api/sms/verify`

Без получения данных (простая проверка):

```json
{
    "phone": "+79991234567",
    "code": "123456"
}
```

С получением данных пользователя:

```json
{
    "phone": "+79991234567",
    "code": "123456",
    "api_key": "ваш_апи_ключ"
}
```

> **Безопасность**
> - `api_key` должен совпадать с тем, который отправлял код
> - Данные пользователя доступны только отправителю кода
> - Это защищает от «пробива» пользователей через чужие коды

Успешный ответ (без `api_key`):

```json
{
    "success": true,
    "message": "Code verified successfully"
}
```

Успешный ответ (с `api_key` и правами доступа):

```json
{
    "success": true,
    "message": "Code verified successfully",
    "user_data": {
        "user_id": 123456789,
        "phone": "+79991234567",
        "username": "ivan_ivanov",
        "first_name": "Иван"
    }
}
```

Теперь вы знаете всё о пользователе для регистрации!

---

## Ошибки

| HTTP | Тело ответа |
| :--- | :--- |
| 400 | `{"success": false, "error": "Missing parameters"}` |
| 401 | `{"success": false, "error": "Invalid or inactive API key"}` |
| 403 | `{"success": false, "error": "Phone number mismatch. Register with this number first."}` |
| 429 | `{"success": false, "error": "Too many requests"}` |

---

## Примеры кода

### Python

```python
import requests
import random

API_KEY = "ваш_апи_ключ"
BASE_URL = "https://sms.dreampartners.online/api/sms"

def send_code(phone, code):
    """Отправка кода в Telegram"""
    response = requests.post(f"{BASE_URL}/send", json={
        "api_key": API_KEY,
        "phone": phone,
        "code": code
    })
    return response.json()

def verify_and_get_user(phone, code):
    """Проверка кода и получение данных пользователя"""
    response = requests.post(f"{BASE_URL}/verify", json={
        "phone": phone,
        "code": code,
        "api_key": API_KEY  # Для получения данных пользователя
    })
    return response.json()

# Пример: регистрация через Telegram-бот
def register_user_via_telegram(phone):
    # 1. Генерируем и отправляем код
    code = str(random.randint(100000, 999999))
    result = send_code(phone, code)

    if not result["success"]:
        return {"error": result["error"]}

    # 2. Пользователь получает код в Telegram и вводит на сайте
    user_code = input("Введите код из Telegram: ")

    # 3. Проверяем код и получаем данные пользователя
    verify_result = verify_and_get_user(phone, user_code)

    if verify_result["success"] and "user_data" in verify_result:
        user = verify_result["user_data"]
        print("Пользователь зарегистрирован:")
        print(f"  ID: {user['user_id']}")
        print(f"  Имя: {user['first_name']}")
        print(f"  Username: @{user['username']}")
        print(f"  Телефон: {user['phone']}")

        # Создаём пользователя в своей БД здесь
        return user
    else:
        return {"error": "Неверный код"}

# Использование:
# user = register_user_via_telegram("+79991234567")
```

### JavaScript (Node.js)

```javascript
const axios = require('axios');

const API_KEY = 'ваш_апи_ключ';
const BASE_URL = 'https://sms.dreampartners.online/api/sms';

async function sendCode(phone, code) {
    try {
        const response = await axios.post(`${BASE_URL}/send`, {
            api_key: API_KEY,
            phone: phone,
            code: code
        });
        return response.data;
    } catch (error) {
        console.error('Ошибка:', error.response.data);
        return null;
    }
}

async function verifyAndGetUser(phone, code) {
    try {
        const response = await axios.post(`${BASE_URL}/verify`, {
            phone: phone,
            code: code,
            api_key: API_KEY  // Для получения данных пользователя
        });
        return response.data;
    } catch (error) {
        console.error('Ошибка:', error.response.data);
        return null;
    }
}

// Пример: регистрация через Telegram-бот
async function registerUserViaTelegram(phone, userEnteredCode) {
    // 1. Генерируем и отправляем код
    const code = Math.floor(100000 + Math.random() * 900000).toString();
    const sendResult = await sendCode(phone, code);

    if (!sendResult || !sendResult.success) {
        return { error: 'Не удалось отправить код' };
    }

    // 2. Пользователь вводит код на вашем сайте (userEnteredCode)

    // 3. Проверяем код и получаем данные пользователя
    const verifyResult = await verifyAndGetUser(phone, userEnteredCode);

    if (verifyResult && verifyResult.success && verifyResult.user_data) {
        const user = verifyResult.user_data;
        console.log('Пользователь зарегистрирован:', user);

        // Создаём пользователя в своей БД здесь

        return user;
    } else {
        return { error: 'Неверный код' };
    }
}

// Использование:
// registerUserViaTelegram('+79991234567', '123456')
//     .then(user => console.log(user));
```

### PHP

```php
<?php
$api_key = 'ваш_апи_ключ';
$api_url = 'https://sms.dreampartners.online/api/sms/send';

function sendCode($phone, $code) {
    global $api_key, $api_url;

    $data = array(
        'api_key' => $api_key,
        'phone' => $phone,
        'code' => $code
    );

    $options = array(
        'http' => array(
            'header'  => "Content-type: application/json\r\n",
            'method'  => 'POST',
            'content' => json_encode($data)
        )
    );

    $context = stream_context_create($options);
    $result = file_get_contents($api_url, false, $context);

    return json_decode($result, true);
}

// Использование:
$result = sendCode('+79991234567', '123456');
if ($result['success']) {
    echo "Код отправлен!";
} else {
    echo "Ошибка: " . $result['error'];
}
?>
```

### cURL

```bash
curl -X POST https://sms.dreampartners.online/api/sms/send \
  -H "Content-Type: application/json" \
  -d '{
    "api_key": "ваш_апи_ключ",
    "phone": "+79991234567",
    "code": "123456"
  }'
```

---

## Управление сервисом

Все управление происходит через Telegram-бот:

- включить / выключить сервис
- обновить API-ключ (если скомпрометирован)
- удалить сервис
- просмотреть активные коды

## Безопасность

1. Храните API-ключ в безопасности (переменные окружения, конфиги)
2. Никогда не публикуйте API-ключ в открытом коде
3. Используйте HTTPS для всех запросов
4. Если ключ скомпрометирован — обновите его в боте

## Лимиты

- Умная защита: адаптивные лимиты для крупных сервисов (до 2000+ запросов в минуту)
- Коды действительны 10 минут
- 1 сервис на 1 пользователя
- Защита срабатывает только при подозрительной активности

## Сценарии использования

### Сценарий 1: Простая верификация номера

1. Пользователь вводит номер на вашем сайте
2. Вы генерируете код и отправляете через API
3. Пользователь получает код в Telegram
4. Вводит код на вашем сайте
5. Вы проверяете код через `/api/sms/verify`
6. Номер подтверждён!

### Сценарий 2: Регистрация через Telegram («OAuth-подобная»)

1. Пользователь нажимает «Войти через Telegram» на вашем сайте
2. Вы запрашиваете номер телефона
3. Отправляете код через API на этот номер
4. Пользователь получает код в Telegram-боте и вводит его на вашем сайте
5. Вы проверяете код через `/api/sms/verify` **с вашим API-ключом**
6. Получаете данные пользователя (имя, username, номер)
7. Автоматически регистрируете / авторизуете пользователя!

Это как OAuth, но через Telegram-бот.

## Поддержка

Если возникли проблемы:

1. Проверьте статус API: `GET https://sms.dreampartners.online/api/sms/status`
2. Убедитесь, что сервис включён в боте [@dream_smsbot](https://t.me/dream_smsbot)
3. Проверьте правильность номера телефона и API-ключа
4. Обратитесь в поддержку: [@dreamcatch_r](https://t.me/dreamcatch_r)
