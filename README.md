# dreamSms

SMS activation service with Telegram bot and REST API.

Buy virtual phone numbers and receive SMS activation codes directly in Telegram. Useful if you don't want to pay for real SIM cards for service activations. Integrates with dreamID SSO.

## Features

- Virtual number purchasing
- SMS code receiving via Telegram bot
- REST API for third-party integrations
- DreamID SSO authentication
- Admin dashboard (`/admin`) with SSO login, service & activation management
- QR code login: scan a dreamID QR code with a photo in the bot to authorize a web session
- Web landing page (`/`) and public API docs page (`/activate`)

## Stack

![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-000000?style=flat&logo=flask&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?style=flat&logo=javascript&logoColor=black)
![SQLite](https://img.shields.io/badge/SQLite-003B57?style=flat&logo=sqlite&logoColor=white)

## Setup

```bash
pip install -r requirements.txt
```

Set environment variables:
```env
BOT_TOKEN=your_bot_token
DREAMID_CLIENT_SECRET=your_sso_secret
SECRET_KEY=your_flask_session_secret
TELEGRAM_API_BASE=https://api.telegram.org
```

Optional:
```env
ADMIN_ID=your_telegram_id
DREAMID_AUTH_URL=https://auth.dreampartners.online
AUTH_BASE_URL=https://auth.dreampartners.online
```

```bash
python bot.py
```

## QR login

The bot accepts photos: send a screenshot of a dreamID QR code and the bot verifies it via the auth service, logging the web session in without entering credentials. Requires `Pillow` + `pyzbar` (see `requirements.txt`).

## Admin panel

See `ADMIN_SETUP_UPDATED.md` for the admin panel setup notes. Helper scripts for registering the `sms_admin` dreamID OAuth client are included (`register_dreamid_client.py`, `quick_register_client.sh`).

## API

Endpoint reference: `API.txt`, interactive docs served at `/activate`.

## Contact

Telegram: [@dreamcatch_r](https://t.me/dreamcatch_r)
